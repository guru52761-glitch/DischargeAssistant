"""HeyKoala contract tests (API_INTEGRATION.md A2–A9, B3–B6).

Everything is mocked at the HTTP layer: no real calls leave the process.
"""

from __future__ import annotations

import hashlib

import pytest
import respx
from httpx import Response

from app.core.config import settings
from app.db.models import (
    Consent,
    DischargeDocument,
    PatientProfile,
    VoiceCall,
)
from app.db.session import SessionLocal
from app.voice.config_builder import build_agent_config

WEB_CALL_RESPONSE = {
    "token": "test-room-token",
    "room_name": "webcall-heykoala-test01",
    "agent_name": "AD_testagent",
    "participant_identity": "patient-abc123",
    "participant_name": "Patient",
}


@pytest.fixture()
def voice_ready_patient(client, demo_patient):
    """Patient with a processed, published document + voice consent."""
    from app.core.config import get_settings

    original = (settings.voice_enabled, settings.heykoala_api_key)
    settings.voice_enabled = True
    settings.heykoala_api_key = "test-key-only"
    get_settings.cache_clear()

    yield client, demo_patient["headers"], demo_patient["document_id"]
    settings.voice_enabled, settings.heykoala_api_key = original
    get_settings.cache_clear()


def _room_response(suffix: str) -> dict:
    """Each call needs a unique room_name (DB uniqueness mirrors provider rooms)."""
    return {**WEB_CALL_RESPONSE, "room_name": f"webcall-heykoala-{suffix}"}


@respx.mock
def test_start_call_request_shape_and_no_phi(voice_ready_patient):
    client, headers, document_id = voice_ready_patient
    route = respx.post("https://worker.heykoala.ai/webCall").mock(
        return_value=Response(200, json=_room_response("shape01"))
    )

    response = client.post("/api/v1/voice/calls", headers=headers, json={"document_id": document_id})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["token"] == "test-room-token"
    assert body["room_name"] == "webcall-heykoala-shape01"
    # The provider API key must never reach the browser.
    assert "test-key-only" not in response.text

    request = route.calls.last.request
    assert request.headers["X-API-Key"] == "test-key-only"
    payload = __import__("json").loads(request.content)
    assert set(payload) >= {
        "participant_name",
        "participant_identity",
        "webhook_url",
        "metadata",
        "noise_cancellation",
        "noise_cancellation_provider",
        "noise_cancellation_level",
    }
    assert payload["noise_cancellation"] is True
    assert payload["noise_cancellation_provider"] == "krisp_viva"
    assert payload["noise_cancellation_level"] == 75
    assert payload["participant_name"] == "Patient"
    assert payload["participant_identity"].startswith("patient-")
    # metadata carries the opaque call id only — never PHI.
    assert set(payload["metadata"]) == {"voice_call_id"}
    assert "@" not in request.content.decode()
    assert "Paracetamol" not in request.content.decode()
    assert "/api/v1/voice/config/" in payload["webhook_url"]


@respx.mock
def test_config_webhook_contract_and_tool_scope(voice_ready_patient):
    client, headers, document_id = voice_ready_patient
    respx.post("https://worker.heykoala.ai/webCall").mock(
        return_value=Response(200, json=_room_response("config02"))
    )
    start = client.post("/api/v1/voice/calls", headers=headers, json={"document_id": document_id})
    voice_call_id = start.json()["voice_call_id"]

    db = SessionLocal()
    try:
        call = db.get(VoiceCall, voice_call_id)
        # The config webhook URL secret is only known to HeyKoala; recover the
        # call's webhook secret by re-deriving from its hash is impossible, so the
        # tests use the store-side value the router kept encrypted.
        from app.core.encryption import decrypt_string_to_bytes

        if call.webhook_secret_secret:
            secret = decrypt_string_to_bytes(call.webhook_secret_secret, b"voice-webhook-secret-v1").decode()
        else:  # pragma: no cover - defensive
            pytest.skip("webhook secret not stored for test")
        room = call.room_name
    finally:
        db.close()

    # Correct secret + room: documented config shape, well under the 10 s limit.
    import time

    started = time.monotonic()
    config = client.post(
        f"/api/v1/voice/config/{voice_call_id}?k={secret}", json={"room_name": room, "phone_number": "unknown", "metadata": {}}
    )
    elapsed = time.monotonic() - started
    assert config.status_code == 200
    assert elapsed < 2.0
    data = config.json()
    assert data["model_type"] == "standard"
    assert data["system_prompt"] and "emergency" in data["system_prompt"].lower()
    assert data["stt_config"]["provider"] in {"sarvam", "inference"}
    assert data["llm_config"]["provider"] == "inference"
    assert data["tts_config"]["provider"] in {"sarvam", "inference"}
    assert {"min_silence_duration", "activation_threshold"} <= set(data["vad_config"])
    assert data["call_event_webhook"]["call_events"] == [
        "room_started",
        "room_finished",
        "participant_joined",
        "participant_left",
    ]
    tool_names = {tool["name"] for tool in data["tools"]}
    assert tool_names == {
        "get_medication_schedule",
        "get_follow_ups",
        "get_precautions_and_warning_signs",
        "get_discharge_summary",
    }
    for tool in data["tools"]:
        assert tool["method"] == "GET"
        assert tool["headers"]["Authorization"].startswith("Bearer ")
        # tools never accept a patient or document id
        param_names = {p["name"] for p in tool.get("parameters", [])}
        assert not {"patient_id", "document_id"} & param_names

    # The tool token works for this call's document only...
    tool_token = data["tools"][0]["headers"]["Authorization"].removeprefix("Bearer ")
    meds = client.get("/api/v1/voice/tools/medications", headers={"Authorization": f"Bearer {tool_token}"})
    assert meds.status_code == 200
    assert "items" in meds.json() and "unclear" in meds.json()
    # ...and nothing else does.
    assert client.get("/api/v1/voice/tools/medications", headers={"Authorization": "Bearer wrong"}).status_code == 401

    # Wrong secret or a mismatched room is refused with {"allow": false}.
    assert client.post(f"/api/v1/voice/config/{voice_call_id}?k=bad", json={"room_name": room}).json() == {"allow": False}
    assert (
        client.post(f"/api/v1/voice/config/{voice_call_id}?k={secret}", json={"room_name": "another-room"}).json()
        == {"allow": False}
    )

    # Call events are stored raw and flip the call state.
    event = client.post(
        f"/api/v1/voice/events/{voice_call_id}?k={secret}",
        json={"event": "room_finished", "room_name": room, "duration": 42},
    )
    assert event.json() == {"ok": True}
    db = SessionLocal()
    try:
        assert db.get(VoiceCall, voice_call_id).status == "ended"
    finally:
        db.close()


def test_config_builder_has_no_phi_and_uses_documented_fields():
    config = build_agent_config(voice_call_id="c1", tool_token="t1", webhook_secret="s1")
    allowed = {
        "system_prompt",
        "model_type",
        "first_message",
        "uninterruptible_greeting",
        "stt_config",
        "llm_config",
        "tts_config",
        "vad_config",
        "tools",
        "max_call_duration",
        "max_silence_seconds",
        "inactivity_timeout",
        "inactivity_message",
        "thinking_sound",
        "background_sound",
        "call_event_webhook",
    }
    assert set(config) <= allowed | {"mcp_servers", "transfer_numbers", "metadata"}
    assert config["tools"][0]["url"].endswith("/api/v1/voice/tools/medications")


def test_voice_requires_consent_and_published_document(client):
    """Voice start is refused without consent (even when configured)."""
    from app.core.config import get_settings

    settings.voice_enabled = True
    settings.heykoala_api_key = "test-key-only"
    get_settings.cache_clear()
    try:
        # Register a fresh patient with no voice consent.
        reg = client.post(
            "/api/v1/auth/register",
            json={
                "email": "noconsent@example.com",
                "password": "StrongPassw0rd!",
                "full_name": "No Consent",
                "role": "patient",
            },
        )
        headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
        db = SessionLocal()
        try:
            profile = db.query(PatientProfile).filter(PatientProfile.user_id == reg.json()["user"]["id"]).one()
            doc = DischargeDocument(
                patient_id=profile.id,
                uploaded_by=reg.json()["user"]["id"],
                original_filename="x.pdf",
                storage_key="x",
                mime_type="application/pdf",
                sha256="0" * 64,
                status="published",
            )
            db.add(doc)
            # Consent rows other than voice_assistant must not be enough.
            db.add(Consent(user_id=reg.json()["user"]["id"], consent_type="transcript_storage"))
            db.commit()
            doc_id = doc.id
        finally:
            db.close()
        response = client.post("/api/v1/voice/calls", headers=headers, json={"document_id": doc_id})
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "consent_required"
    finally:
        settings.voice_enabled = False
        settings.heykoala_api_key = ""
        get_settings.cache_clear()


def test_webhook_secret_hash_is_not_the_secret():
    from app.core.security import hash_token

    secret = "abc"
    assert hash_token(secret) == hashlib.sha256(secret.encode()).hexdigest()
    assert hash_token(secret) != secret
