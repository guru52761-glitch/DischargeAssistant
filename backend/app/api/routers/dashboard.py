"""Dashboard extras: reminders, impact metrics, profile page data."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_or_create_patient_profile, patient_document_or_404
from app.core.config import settings
from app.core.errors import api_error
from app.db.models import DischargeDocument, ExtractedItem, Reminder, User
from app.db.session import get_db
from app.schemas import ImpactOut, ReminderOut
from app.services.indicators import compute_impact

router = APIRouter(tags=["dashboard"])


@router.get("/documents/{document_id}/reminders", response_model=list[ReminderOut])
def list_reminders(document_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    doc = patient_document_or_404(db, user, document_id)
    rows = (
        db.query(Reminder)
        .filter(Reminder.document_id == doc.id, Reminder.status != "cancelled")
        .order_by(Reminder.fire_at)
        .limit(60)
        .all()
    )
    return [
        ReminderOut(
            id=r.id,
            reminder_type=r.reminder_type,
            title=r.title,
            body=r.body,
            fire_at=r.fire_at.isoformat(),
            status=r.status,
            source_item_id=r.source_item_id,
        )
        for r in rows
    ]


@router.post("/reminders/{reminder_id}/ack")
def acknowledge_reminder(reminder_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    profile = get_or_create_patient_profile(db, user)
    reminder = db.get(Reminder, reminder_id)
    if reminder is None or reminder.patient_id != profile.id:
        raise api_error(404, "not_found", "Reminder not found.")
    reminder.status = "acknowledged"
    return {"ok": True}


@router.get("/documents/{document_id}/impact", response_model=ImpactOut)
def impact(document_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    doc = patient_document_or_404(db, user, document_id)
    items = db.query(ExtractedItem).filter(ExtractedItem.document_id == doc.id).all()
    return compute_impact(db, doc, items)


@router.get("/dashboard/overview")
def overview(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Everything the patient home needs in one call."""
    if user.role != "patient":
        return {
            "patient": {"first_name": (user.full_name or "Staff").split()[0]},
            "documents": [],
            "upcoming_reminders": [],
            "voice_enabled": settings.voice_enabled and bool(settings.heykoala_api_key),
            "disclaimer": "This assistant explains your discharge document. It does not replace your doctor.",
        }
    profile = get_or_create_patient_profile(db, user)
    docs = (
        db.query(DischargeDocument)
        .filter(
            DischargeDocument.patient_id == profile.id,
            DischargeDocument.deleted_at.is_(None),
            DischargeDocument.status.in_(
                ["published", "verified", "needs_review", "uploaded", "extracting_text",
                 "extracting", "organizing", "simplifying", "verifying", "failed"]
            ),
        )
        .order_by(DischargeDocument.created_at.desc())
        .all()
    )
    upcoming = (
        db.query(Reminder)
        .filter(
            Reminder.patient_id == profile.id,
            Reminder.status == "scheduled",
            Reminder.fire_at >= datetime.now(UTC),
        )
        .order_by(Reminder.fire_at)
        .limit(5)
        .all()
    )
    return {
        "patient": {"first_name": (user.full_name or "Patient").split()[0]},
        "documents": [
            {
                "id": d.id,
                "filename": d.original_filename,
                "status": d.status,
                "created_at": d.created_at.isoformat() if d.created_at else None,
            }
            for d in docs
        ],
        "upcoming_reminders": [
            {
                "id": r.id,
                "type": r.reminder_type,
                "title": r.title,
                "fire_at": r.fire_at.isoformat(),
            }
            for r in upcoming
        ],
        "voice_enabled": settings.voice_enabled and bool(settings.heykoala_api_key),
        "disclaimer": "This assistant explains your discharge document. It does not replace your doctor.",
    }
