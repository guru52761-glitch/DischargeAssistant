"""HeyKoala voice integration (strictly per API_INTEGRATION.md).

Public webhooks are authenticated by per-call secrets; tool endpoints by a
per-call Bearer token bound to one patient + document. No PHI in responses the
agent does not need for speech.
"""

from __future__ import annotations

import secrets
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Body, Depends, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, patient_document_or_404
from app.core.config import settings
from app.core.errors import api_error
from app.core.logging import get_logger, log_event
from app.core.security import constant_time_equals, hash_token, new_opaque_token
from app.db.base import ConsentType, DocumentStatus, VoiceCallStatus, now
from app.db.models import (
    Consent,
    ExtractedItem,
    User,
    VoiceCall,
    VoiceCallEvent,
    VoiceTranscript,
)
from app.db.session import get_db
from app.schemas import StartCallRequest, StartCallResponse, TranscriptMessage
from app.services.audit import audit
from app.voice.client import VoiceUnavailable, start_web_call
from app.voice.config_builder import build_agent_config, provider_summary

router = APIRouter(tags=["voice"])
logger = get_logger("voice")

TOKEN_TTL_SAFETY_SECONDS = 120
REQUIRED_CONSENTS = {ConsentType.VOICE_ASSISTANT}


# ── helpers ─────────────────────────────────────────────────────────────
def _has_consent(db: Session, user_id: str, consent_type: str) -> bool:
    return (
        db.query(Consent)
        .filter(
            Consent.user_id == user_id,
            Consent.consent_type == consent_type,
            Consent.withdrawn_at.is_(None),
        )
        .first()
        is not None
    )


def _call_by_secret(db: Session, voice_call_id: str, secret: str) -> VoiceCall | None:
    call = db.get(VoiceCall, voice_call_id)
    if call is None or not secret:
        return None
    if call.webhook_secret_hash != hash_token(secret):
        return None
    return call


def _tool_call_from_token(db: Session, authorization: str | None) -> VoiceCall | None:
    if not authorization or not authorization.lower().startswith("bearer "):
        return None
    token = authorization.split(" ", 1)[1].strip()
    call = db.query(VoiceCall).filter(VoiceCall.tool_token_hash == hash_token(token)).first()
    if call is None:
        return None
    now_ts = datetime.now(UTC)
    expires = call.tool_token_expires_at
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=UTC)
    if expires < now_ts or call.status in {VoiceCallStatus.ENDED, VoiceCallStatus.FAILED, VoiceCallStatus.REFUSED}:
        return None
    return call


def _verified_items(db: Session, call: VoiceCall) -> list[ExtractedItem]:
    return (
        db.query(ExtractedItem)
        .filter(
            ExtractedItem.document_id == call.document_id,
            ExtractedItem.status.in_(["verified", "corrected"]),
        )
        .order_by(ExtractedItem.display_order)
        .all()
    )


def _unclear_items(db: Session, call: VoiceCall) -> list[str]:
    from app.db.models import ReviewFlag

    labels: list[str] = []
    flags = (
        db.query(ReviewFlag)
        .filter(ReviewFlag.document_id == call.document_id, ReviewFlag.status == "open")
        .limit(6)
        .all()
    )
    for flag in flags:
        item = db.get(ExtractedItem, flag.item_id) if flag.item_id else None
        if item and item.item_type == "medication" and item.medication:
            labels.append(f"The details for one medicine ({item.medication.name}) are unclear in your document.")
        elif item and item.item_type == "follow_up":
            labels.append("A follow-up detail is unclear in your document.")
        else:
            labels.append("One detail in your document is unclear.")
    return labels[:4]


# ── start / end call (authenticated patient) ────────────────────────────
@router.post("/voice/calls", response_model=StartCallResponse)
def start_call(
    payload: StartCallRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    if not settings.voice_enabled or not settings.heykoala_api_key:
        raise api_error(
            503,
            "voice_not_configured",
            "The voice assistant is not set up on this server yet. Please use text chat.",
        )
    if not _has_consent(db, user.id, ConsentType.VOICE_ASSISTANT):
        raise api_error(403, "consent_required", "Please accept the voice assistant consent first.")
    doc = patient_document_or_404(db, user, payload.document_id)
    if doc.status not in {DocumentStatus.PUBLISHED, DocumentStatus.VERIFIED, DocumentStatus.NEEDS_REVIEW}:
        raise api_error(409, "not_ready", "Voice is available once your document is processed.")

    from app.core.encryption import encrypt_bytes_to_string

    webhook_secret = new_opaque_token(24)
    tool_token = new_opaque_token(32)
    ttl = settings.voice_max_call_seconds + TOKEN_TTL_SAFETY_SECONDS
    call = VoiceCall(
        patient_id=doc.patient_id,
        document_id=doc.id,
        started_by=user.id,
        participant_identity=f"patient-{secrets.token_hex(6)}",  # opaque, not PHI
        webhook_secret_hash=hash_token(webhook_secret),
        webhook_secret_secret=encrypt_bytes_to_string(webhook_secret.encode(), b"voice-webhook-secret-v1"),
        tool_token_hash=hash_token(tool_token),
        tool_token_secret=encrypt_bytes_to_string(tool_token.encode(), b"voice-tool-token-v1"),
        tool_token_expires_at=datetime.now(UTC) + timedelta(seconds=ttl),
        status=VoiceCallStatus.REQUESTED,
    )
    db.add(call)
    db.flush()

    base = settings.public_base_url.rstrip("/")
    try:
        result = start_web_call(
            participant_name="Patient",
            participant_identity=call.participant_identity,
            webhook_url=f"{base}/api/v1/voice/config/{call.id}?k={webhook_secret}",
            metadata={"voice_call_id": call.id},
        )
    except VoiceUnavailable as exc:
        call.status = VoiceCallStatus.FAILED
        audit(db, action="voice.call_failed", actor_user_id=user.id, details={"reason": str(exc)})
        raise api_error(
            503, "voice_unavailable", "The voice assistant could not be reached. Please use text chat."
        ) from exc

    call.room_name = result.get("room_name")
    call.agent_name = result.get("agent_name")
    call.status = VoiceCallStatus.TOKEN_ISSUED
    audit(db, action="voice.call_started", actor_user_id=user.id, entity_type="voice_call", entity_id=call.id)
    # The tool token is only delivered through the config webhook; we return the
    # room token to the browser, never the API key.
    summary = provider_summary()
    return StartCallResponse(
        voice_call_id=call.id,
        token=result["token"],
        room_name=call.room_name,
        agent_name=call.agent_name,
        stt=summary["stt"],
        llm=summary["llm"],
        tts=summary["tts"],
    )


@router.post("/voice/calls/{voice_call_id}/end")
def end_call(voice_call_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    call = db.get(VoiceCall, voice_call_id)
    if call is None or call.started_by != user.id:
        raise api_error(404, "not_found", "Call not found.")
    if call.status not in {VoiceCallStatus.ENDED, VoiceCallStatus.FAILED}:
        call.status = VoiceCallStatus.ENDED
        call.ended_at = datetime.now(UTC)
        call.tool_token_expires_at = datetime.now(UTC)  # revoke immediately
    audit(db, action="voice.call_ended", actor_user_id=user.id, entity_type="voice_call", entity_id=call.id)
    return {"ok": True}


@router.post("/voice/calls/{voice_call_id}/transcript")
def store_transcript(
    voice_call_id: str,
    messages: list[TranscriptMessage],
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    call = db.get(VoiceCall, voice_call_id)
    if call is None or call.started_by != user.id:
        raise api_error(404, "not_found", "Call not found.")
    if not _has_consent(db, user.id, ConsentType.TRANSCRIPT_STORAGE):
        return {"stored": 0, "reason": "transcript_storage_consent_not_granted"}
    stored = 0
    for message in messages[:200]:
        db.add(
            VoiceTranscript(
                voice_call_id=call.id,
                speaker=message.speaker[:40],
                text=message.text[:2000],
                spoken_at=now(),
            )
        )
        stored += 1
    return {"stored": stored}


# ── public webhooks (per-call secret) ───────────────────────────────────
@router.post("/voice/config/{voice_call_id}")
async def config_webhook(
    voice_call_id: str,
    request: Request,
    k: str = Query(default=""),
    db: Session = Depends(get_db),
):
    body = {}
    try:
        body = await request.json()
    except Exception:
        body = {}
    call = _call_by_secret(db, voice_call_id, k)
    if call is None:
        log_event(logger, "voice.config_refused", reason="bad_secret")
        return JSONResponse({"allow": False})
    room_name = (body or {}).get("room_name")
    if call.room_name and room_name and room_name != call.room_name:
        log_event(logger, "voice.config_refused", reason="room_mismatch")
        return JSONResponse({"allow": False})
    # freshness: a call must configure within 5 minutes of token issue
    age = datetime.now(UTC) - (call.created_at.replace(tzinfo=UTC) if call.created_at.tzinfo is None else call.created_at)
    if age.total_seconds() > 300 or call.status in {VoiceCallStatus.ENDED, VoiceCallStatus.FAILED}:
        call.status = VoiceCallStatus.REFUSED
        log_event(logger, "voice.config_refused", reason="stale_or_closed")
        return JSONResponse({"allow": False})
    if call.status == VoiceCallStatus.REQUESTED:
        log_event(logger, "voice.config_refused", reason="token_not_issued")
        return JSONResponse({"allow": False})
    if call.tool_token_expires_at.replace(tzinfo=UTC) < datetime.now(UTC):
        return JSONResponse({"allow": False})

    # Rebuild the tool token from the stored hash is impossible by design; the
    # token itself must be recoverable for the config. We keep a short-lived copy
    # encrypted in the DB via a deterministic re-issue:
    tool_token = _issue_tool_token_for(call, db)
    config = build_agent_config(voice_call_id=call.id, tool_token=tool_token, webhook_secret=k)
    call.config_served_at = datetime.now(UTC)
    call.status = VoiceCallStatus.CONFIGURED
    audit(db, action="voice.config_served", actor_type="heykoala_webhook", entity_type="voice_call", entity_id=call.id)
    return JSONResponse(config)


def _issue_tool_token_for(call: VoiceCall, db: Session) -> str:
    """The webhook needs the raw tool token; it is stored encrypted (recoverable only
    server-side) alongside the hash used for request validation."""
    from app.core.encryption import decrypt_string_to_bytes, encrypt_bytes_to_string

    if call.tool_token_secret:  # type: ignore[attr-defined]
        return decrypt_string_to_bytes(call.tool_token_secret, b"voice-tool-token-v1").decode()
    token = new_opaque_token(32)
    call.tool_token_hash = hash_token(token)  # type: ignore[attr-defined]
    call.tool_token_secret = encrypt_bytes_to_string(token.encode(), b"voice-tool-token-v1")  # type: ignore[attr-defined]
    db.flush()
    return token


@router.post("/voice/events/{voice_call_id}")
async def call_events(
    voice_call_id: str,
    request: Request,
    k: str = Query(default=""),
    db: Session = Depends(get_db),
    payload: dict = Body(default_factory=dict),
):
    call = _call_by_secret(db, voice_call_id, k)
    if call is None:
        return {"ok": False}
    room_name = payload.get("room_name") or payload.get("room")
    db.add(
        VoiceCallEvent(
            voice_call_id=call.id,
            room_name=room_name,
            event_type=str(payload.get("event") or payload.get("event_type") or "unknown")[:60],
            payload=payload,
        )
    )
    event_type = str(payload.get("event") or payload.get("event_type") or "")
    call.last_event = event_type[:60]
    if event_type == "room_started":
        call.status = VoiceCallStatus.ACTIVE
    elif event_type == "room_finished":
        call.status = VoiceCallStatus.ENDED
        call.ended_at = datetime.now(UTC)
        call.tool_token_expires_at = datetime.now(UTC)
        duration = payload.get("duration")
        if isinstance(duration, (int, float)):
            call.duration_seconds = int(duration)
    return {"ok": True}


# ── tool endpoints (per-call token) ─────────────────────────────────────
def _speak_items(items: list[ExtractedItem], limit: int = 8) -> list[dict]:
    return [
        {"id": item.id, "text": item.effective_text, "status": item.status}
        for item in items[:limit]
    ]


@router.get("/voice/tools/medications")
def tool_medications(
    request: Request,
    time_slot: str | None = Query(default=None),
    db: Session = Depends(get_db),
):
    call = _tool_call_from_token(db, request.headers.get("authorization"))
    if call is None:
        raise api_error(401, "invalid_tool_token", "Tool token is invalid or expired.")
    items = _verified_items(db, call)
    meds = [i for i in items if i.item_type == "medication"]
    if time_slot:
        filtered = []
        for med in meds:
            if med.medication and any(s.slot_label == time_slot for s in med.medication.schedules):
                filtered.append(med)
        meds = filtered
    return {"items": _speak_items(meds), "unclear": _unclear_items(db, call)}


@router.get("/voice/tools/follow-ups")
def tool_follow_ups(request: Request, db: Session = Depends(get_db)):
    call = _tool_call_from_token(db, request.headers.get("authorization"))
    if call is None:
        raise api_error(401, "invalid_tool_token", "Tool token is invalid or expired.")
    items = _verified_items(db, call)
    return {
        "items": _speak_items([i for i in items if i.item_type == "follow_up"]),
        "unclear": _unclear_items(db, call),
    }


@router.get("/voice/tools/instructions")
def tool_instructions(
    request: Request,
    category: str | None = Query(default=None),
    db: Session = Depends(get_db),
):
    call = _tool_call_from_token(db, request.headers.get("authorization"))
    if call is None:
        raise api_error(401, "invalid_tool_token", "Tool token is invalid or expired.")
    items = _verified_items(db, call)
    allowed = {"precaution", "warning_sign", "diet", "activity"}
    selected = [
        i for i in items if i.item_type in (allowed if category is None else {category} if category in allowed else allowed)
    ]
    return {"items": _speak_items(selected), "unclear": _unclear_items(db, call)}


@router.get("/voice/tools/summary")
def tool_summary(request: Request, db: Session = Depends(get_db)):
    call = _tool_call_from_token(db, request.headers.get("authorization"))
    if call is None:
        raise api_error(401, "invalid_tool_token", "Tool token is invalid or expired.")
    items = _verified_items(db, call)
    return {
        "items": _speak_items([i for i in items if i.item_type in {"summary", "diagnosis"}]),
        "unclear": _unclear_items(db, call),
    }


__all__ = ["router", "constant_time_equals"]
