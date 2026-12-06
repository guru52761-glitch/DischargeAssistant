from __future__ import annotations

import secrets
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_client_ip, get_current_user
from app.core.config import get_settings
from app.core.encryption import get_encryptor, safe_decrypt_text
from app.core.permissions import assert_can_view_document
from app.core.security import generate_opaque_token, hash_token
from app.db.models.documents import DischargeDocument
from app.db.models.enums import (
    ConsentType,
    DocumentStatus,
    ItemStatus,
    ItemType,
    VoiceCallStatus,
)
from app.db.models.identity import Consent, PatientProfile, User
from app.db.models.pipeline import ExtractedItem
from app.db.models.voice import VoiceCall, VoiceCallEvent, VoiceTranscript
from app.db.session import get_db
from app.services.audit import record_audit
from app.voice.client import VoiceProviderError, create_heykoala_web_call, voice_readiness
from app.voice.config_builder import build_agent_config

router = APIRouter(prefix="/voice", tags=["voice"])


class StartVoiceCallRequest(BaseModel):
    document_id: uuid.UUID


class TranscriptSegmentRequest(BaseModel):
    speaker: str
    text: str


@router.get("/status")
def voice_status(_user: User = Depends(get_current_user)) -> dict:
    """Tell the UI whether voice is available and, if not, why (no secrets)."""
    return voice_readiness()


@router.post("/calls")
def start_voice_call(
    body: StartVoiceCallRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    doc = db.get(DischargeDocument, body.document_id)
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    assert_can_view_document(db, user, doc)

    if doc.status not in {DocumentStatus.PUBLISHED, DocumentStatus.VERIFIED, DocumentStatus.NEEDS_REVIEW}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Your recovery plan is not ready yet, so the voice assistant cannot answer questions about it.",
        )

    readiness = voice_readiness()
    if not readiness["enabled"]:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Voice assistant is not available: " + " ".join(readiness["problems"]),
        )

    consent = db.scalar(
        select(Consent).where(
            Consent.user_id == user.id,
            Consent.consent_type == ConsentType.VOICE_ASSISTANT,
            Consent.withdrawn_at.is_(None),
        )
    )
    if not consent:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Please agree to the voice assistant consent before starting a call.",
        )

    profile = db.scalar(select(PatientProfile).where(PatientProfile.user_id == user.id))
    if not profile:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Patient profile required")

    settings = get_settings()
    webhook_secret = generate_opaque_token(24)
    tool_token = generate_opaque_token(24)
    participant_identity = f"p_{uuid.uuid4().hex[:16]}"
    call_id = uuid.uuid4()

    call = VoiceCall(
        id=call_id,
        patient_id=profile.id,
        document_id=doc.id,
        started_by=user.id,
        participant_identity=participant_identity,
        webhook_secret_hash=hash_token(webhook_secret),
        tool_token_hash=hash_token(tool_token),
        tool_token_expires_at=datetime.now(timezone.utc) + timedelta(seconds=settings.voice_max_call_seconds + 120),
        status=VoiceCallStatus.REQUESTED,
    )
    db.add(call)
    db.flush()

    first_name = (safe_decrypt_text(user.full_name) or "Patient").split()[0]
    webhook_url = f"{settings.public_base_url.rstrip('/')}/api/v1/voice/config/{call.id}?k={webhook_secret}"

    try:
        wk = create_heykoala_web_call(
            participant_name=first_name,
            participant_identity=participant_identity,
            webhook_url=webhook_url,
            voice_call_id=str(call.id),
        )
    except VoiceProviderError as exc:
        call.status = VoiceCallStatus.FAILED
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=exc.public_message,
        ) from exc

    call.room_name = wk.room_name
    call.agent_name = wk.agent_name
    call.status = VoiceCallStatus.TOKEN_ISSUED

    record_audit(
        db,
        action="voice.call_started",
        entity_type="voice_call",
        entity_id=call.id,
        actor_user_id=user.id,
        ip_address=get_client_ip(request),
    )
    db.commit()

    return {
        "voice_call_id": str(call.id),
        "token": wk.token,
        "room_name": wk.room_name,
    }


@router.post("/config/{voice_call_id}")
async def voice_config_webhook(
    voice_call_id: uuid.UUID,
    request: Request,
    k: str = Query(...),
    db: Session = Depends(get_db),
) -> dict:
    call = db.get(VoiceCall, voice_call_id)
    if not call:
        return {"allow": False}

    # Constant-time secret check
    if not secrets.compare_digest(call.webhook_secret_hash, hash_token(k)):
        call.status = VoiceCallStatus.REFUSED
        db.commit()
        return {"allow": False}

    body = await request.json()
    room_name = body.get("room_name")
    if not room_name or room_name != call.room_name:
        call.status = VoiceCallStatus.REFUSED
        db.commit()
        return {"allow": False}

    # Freshness check: under 5 minutes since creation
    now = datetime.now(timezone.utc)
    created = call.created_at if call.created_at.tzinfo else call.created_at.replace(tzinfo=timezone.utc)
    if (now - created) > timedelta(minutes=5):
        call.status = VoiceCallStatus.REFUSED
        db.commit()
        return {"allow": False}

    # Issue a fresh per-call tool token when config is served
    fresh_tool_token = generate_opaque_token(24)
    call.tool_token_hash = hash_token(fresh_tool_token)
    call.config_served_at = now
    call.status = VoiceCallStatus.CONFIGURED

    profile = db.get(PatientProfile, call.patient_id)
    pref_lang = profile.preferred_language if profile else "en-IN"
    db.commit()

    return build_agent_config(
        voice_call_id=str(call.id),
        webhook_secret=k,
        tool_token=fresh_tool_token,
        preferred_language=pref_lang,
    )


@router.post("/events/{voice_call_id}")
async def voice_events_webhook(
    voice_call_id: uuid.UUID,
    request: Request,
    k: str = Query(...),
    db: Session = Depends(get_db),
) -> dict[str, bool]:
    call = db.get(VoiceCall, voice_call_id)
    if not call or not secrets.compare_digest(call.webhook_secret_hash, hash_token(k)):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid webhook secret")

    payload = await request.json()
    event_type = str(payload.get("event") or payload.get("event_type") or "unknown")
    room_name = str(payload.get("room_name") or call.room_name or "")

    db.add(
        VoiceCallEvent(
            voice_call_id=call.id,
            room_name=room_name,
            event_type=event_type,
            payload=payload,
        )
    )
    if event_type == "room_started":
        call.status = VoiceCallStatus.ACTIVE
    elif event_type == "room_finished":
        call.status = VoiceCallStatus.ENDED
        call.ended_at = datetime.now(timezone.utc)
    db.commit()
    return {"ok": True}


@router.post("/calls/{voice_call_id}/end")
def end_voice_call(
    voice_call_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    call = db.get(VoiceCall, voice_call_id)
    if not call or call.started_by != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Voice call not found")
    now = datetime.now(timezone.utc)
    call.status = VoiceCallStatus.ENDED
    call.ended_at = now
    call.tool_token_expires_at = now
    db.commit()
    return {"status": call.status.value}


@router.post("/calls/{voice_call_id}/transcript", status_code=status.HTTP_201_CREATED)
def save_voice_transcript(
    voice_call_id: uuid.UUID,
    body: TranscriptSegmentRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    call = db.get(VoiceCall, voice_call_id)
    if not call or call.started_by != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Voice call not found")

    consent = db.scalar(
        select(Consent).where(
            Consent.user_id == user.id,
            Consent.consent_type == ConsentType.TRANSCRIPT_STORAGE,
            Consent.withdrawn_at.is_(None),
        )
    )
    if not consent:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Transcript storage consent not granted")

    enc = get_encryptor()
    db.add(
        VoiceTranscript(
            voice_call_id=call.id,
            speaker=body.speaker,
            text=enc.encrypt_text(body.text) or "",
        )
    )
    db.commit()
    return {"status": "saved"}


def _authenticate_tool_call(authorization: str | None, db: Session) -> VoiceCall:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing tool token")
    token = authorization.split(" ", 1)[1].strip()
    call = db.scalar(select(VoiceCall).where(VoiceCall.tool_token_hash == hash_token(token)))
    if not call:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid tool token")

    now = datetime.now(timezone.utc)
    exp = call.tool_token_expires_at
    if exp.tzinfo is None:
        exp = exp.replace(tzinfo=timezone.utc)
    if exp <= now or call.status == VoiceCallStatus.ENDED:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Tool token expired")
    return call


def _get_verified_and_unclear(db: Session, document_id: uuid.UUID, item_types: list[ItemType]) -> tuple[list[ExtractedItem], list[str]]:
    items = db.scalars(
        select(ExtractedItem)
        .where(ExtractedItem.document_id == document_id, ExtractedItem.item_type.in_(item_types))
        .order_by(ExtractedItem.display_order.asc())
    ).all()
    verified = [it for it in items if it.status in {ItemStatus.VERIFIED, ItemStatus.CORRECTED}]
    unclear = [
        f"One {it.item_type.value.replace('_', ' ')} detail is unclear in your document."
        for it in items
        if it.status == ItemStatus.FLAGGED
    ]
    return verified, unclear


@router.get("/tools/medications")
def tool_get_medications(
    time_slot: str | None = None,
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict:
    call = _authenticate_tool_call(authorization, db)
    enc = get_encryptor()
    verified, unclear = _get_verified_and_unclear(db, call.document_id, [ItemType.MEDICATION])
    results = []
    for it in verified:
        if time_slot and it.medication:
            slots = {s.slot_label.lower() for s in it.medication.schedules}
            if time_slot.lower() not in slots:
                continue
        text = (
            enc.decrypt_text(it.corrected_text)
            if it.corrected_text
            else enc.decrypt_text(it.simplified_text) or enc.decrypt_text(it.raw_text) or ""
        )
        results.append({"text": text, "status": "verified"})
    return {"items": results, "unclear": unclear}


@router.get("/tools/follow-ups")
def tool_get_follow_ups(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict:
    call = _authenticate_tool_call(authorization, db)
    enc = get_encryptor()
    verified, unclear = _get_verified_and_unclear(db, call.document_id, [ItemType.FOLLOW_UP])
    return {
        "items": [
            {
                "text": (
                    enc.decrypt_text(it.corrected_text)
                    if it.corrected_text
                    else enc.decrypt_text(it.simplified_text) or enc.decrypt_text(it.raw_text) or ""
                ),
                "status": "verified",
            }
            for it in verified
        ],
        "unclear": unclear,
    }


@router.get("/tools/instructions")
def tool_get_instructions(
    category: str | None = None,
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict:
    call = _authenticate_tool_call(authorization, db)
    enc = get_encryptor()
    allowed = [ItemType.PRECAUTION, ItemType.WARNING_SIGN, ItemType.DIET, ItemType.ACTIVITY]
    target = [ItemType(category)] if category and category in {t.value for t in allowed} else allowed
    verified, unclear = _get_verified_and_unclear(db, call.document_id, target)
    return {
        "items": [
            {
                "category": it.item_type.value,
                "text": (
                    enc.decrypt_text(it.corrected_text)
                    if it.corrected_text
                    else enc.decrypt_text(it.simplified_text) or enc.decrypt_text(it.raw_text) or ""
                ),
                "status": "verified",
            }
            for it in verified
        ],
        "unclear": unclear,
    }


@router.get("/tools/summary")
def tool_get_summary(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict:
    call = _authenticate_tool_call(authorization, db)
    enc = get_encryptor()
    verified, unclear = _get_verified_and_unclear(
        db, call.document_id, [ItemType.DIAGNOSIS, ItemType.SUMMARY]
    )
    return {
        "items": [
            {
                "text": (
                    enc.decrypt_text(it.corrected_text)
                    if it.corrected_text
                    else enc.decrypt_text(it.simplified_text) or enc.decrypt_text(it.raw_text) or ""
                ),
                "status": "verified",
            }
            for it in verified
        ],
        "unclear": unclear,
    }
