"""Builds the patient-facing recovery plan (and the reviewer view) from stored items.

Every item carries its source spans so the UI can show exactly where it came from
(CLAUDE.md rule 4). Flagged items are replaced by the "unclear" message for patients.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.base import provider_status
from app.agents.simplification import jargon_terms
from app.core.encryption import safe_decrypt_text
from app.db.models.documents import DischargeDocument, DocumentPage
from app.db.models.engagement import Reminder
from app.db.models.enums import DocumentStatus, FlagStatus, ItemStatus, ItemType
from app.db.models.identity import PatientProfile, User
from app.db.models.pipeline import AgentRun, ExtractedItem, ReviewFlag
from app.db.models.verification import Hospital

DISCLAIMER = "This assistant explains your discharge document. It does not replace your doctor."
UNCLEAR_TEXT = "This detail is unclear in your document. Please confirm with your care team."

STATUS_LABELS = {
    DocumentStatus.UPLOADED: "Queued for processing",
    DocumentStatus.EXTRACTING_TEXT: "Reading the document",
    DocumentStatus.EXTRACTING: "Finding medicines and instructions",
    DocumentStatus.ORGANIZING: "Organizing your plan",
    DocumentStatus.SIMPLIFYING: "Writing it in plain language",
    DocumentStatus.VERIFYING: "Checking everything against the document",
    DocumentStatus.NEEDS_REVIEW: "Ready — some details need confirmation",
    DocumentStatus.VERIFIED: "Verified — awaiting doctor sign-off",
    DocumentStatus.PUBLISHED: "Ready",
    DocumentStatus.FAILED: "Processing failed",
    DocumentStatus.REJECTED: "Could not be read",
    DocumentStatus.ARCHIVED: "Archived",
}
PROCESSING_STATES = {
    DocumentStatus.UPLOADED,
    DocumentStatus.EXTRACTING_TEXT,
    DocumentStatus.EXTRACTING,
    DocumentStatus.ORGANIZING,
    DocumentStatus.SIMPLIFYING,
    DocumentStatus.VERIFYING,
}
READY_STATES = {DocumentStatus.PUBLISHED, DocumentStatus.VERIFIED, DocumentStatus.NEEDS_REVIEW}
_SLOT_ORDER = {"morning": 0, "afternoon": 1, "evening": 2, "night": 3}


def document_title(doc: DischargeDocument) -> str:
    return safe_decrypt_text(doc.original_filename, "Discharge document") or "Discharge document"


def engine_info(db: Session, doc: DischargeDocument) -> dict[str, Any]:
    runs = db.scalars(select(AgentRun).where(AgentRun.document_id == doc.id)).all()
    status = provider_status()
    live_runs = [r for r in runs if r.model_provider != "rules"]
    if live_runs:
        return {
            "mode": "ai",
            "provider": live_runs[0].model_provider,
            "model": live_runs[0].model_id,
            "note": "Processed by the configured AI model, then checked against the document by the verification gate.",
        }
    note = "Processed by the offline rule-based engine (no AI provider configured)."
    if status["provider"] != "mock" and runs:
        note = "The AI provider was unavailable, so the offline rule-based engine was used."
    return {"mode": "rules", "provider": "rules", "model": "deterministic-v1", "note": note if runs else None}


def document_summary(db: Session, doc: DischargeDocument, *, include_patient: bool = False) -> dict[str, Any]:
    hospital = db.get(Hospital, doc.hospital_id) if doc.hospital_id else None
    open_flags = db.scalars(
        select(ReviewFlag.id).where(ReviewFlag.document_id == doc.id, ReviewFlag.status == FlagStatus.OPEN)
    ).all()
    out: dict[str, Any] = {
        "id": str(doc.id),
        "title": document_title(doc),
        "status": doc.status.value,
        "status_label": STATUS_LABELS.get(doc.status, doc.status.value),
        "status_reason": doc.status_reason,
        "processing": doc.status in PROCESSING_STATES,
        "ready": doc.status in READY_STATES,
        "mime_type": doc.mime_type,
        "page_count": doc.page_count,
        "discharge_date": doc.discharge_date.isoformat() if doc.discharge_date else None,
        "created_at": doc.created_at.isoformat(),
        "published_at": doc.published_at.isoformat() if doc.published_at else None,
        "hospital_id": str(doc.hospital_id) if doc.hospital_id else None,
        "hospital_name": hospital.name if hospital else None,
        "source": "hospital" if doc.hospital_id else "self",
        "awaiting_signoff": doc.status == DocumentStatus.VERIFIED,
        "open_flags": len(open_flags),
    }
    if include_patient:
        profile = db.get(PatientProfile, doc.patient_id)
        user = db.get(User, profile.user_id) if profile and profile.user_id else None
        out["patient_name"] = safe_decrypt_text(user.full_name) if user else None
        out["patient_email"] = user.email if user else None
    return out


def _item_text(it: ExtractedItem) -> str:
    if it.corrected_text:
        return safe_decrypt_text(it.corrected_text)
    return safe_decrypt_text(it.simplified_text) or safe_decrypt_text(it.raw_text)


def _sources(it: ExtractedItem, page_numbers: dict) -> list[dict[str, Any]]:
    return [
        {
            "page_number": page_numbers.get(sp.page_id, 1),
            "char_start": sp.char_start,
            "char_end": sp.char_end,
            "quoted_text": safe_decrypt_text(sp.quoted_text),
        }
        for sp in it.source_spans
    ]


def item_payload(it: ExtractedItem, page_numbers: dict, *, reviewer: bool = False) -> dict[str, Any]:
    flagged = it.status == ItemStatus.FLAGGED
    payload: dict[str, Any] = {
        "id": str(it.id),
        "item_type": it.item_type.value,
        "status": it.status.value,
        "display_text": UNCLEAR_TEXT if flagged and not reviewer else _item_text(it),
        "original_text": safe_decrypt_text(it.raw_text),
        "confidence": float(it.confidence) if it.confidence is not None else None,
        "corrected": it.corrected_text is not None,
        "sources": _sources(it, page_numbers),
    }
    if reviewer:
        payload["simplified_text"] = safe_decrypt_text(it.simplified_text) or None
        payload["corrected_text"] = safe_decrypt_text(it.corrected_text) or None
    if it.item_type == ItemType.MEDICATION and it.medication and (not flagged or reviewer):
        m = it.medication
        payload.update(
            {
                "name": safe_decrypt_text(m.name),
                "strength": m.strength,
                "dose": m.dose,
                "route": m.route,
                "frequency_text": m.frequency_text,
                "frequency_code": m.frequency_code,
                "timing_notes": m.timing_notes,
                "with_food": m.with_food,
                "duration_text": m.duration_text,
                "duration_days": m.duration_days,
                "schedules": [
                    {
                        "time_of_day": s.time_of_day.strftime("%H:%M"),
                        "slot_label": s.slot_label,
                        "mapping_rule": s.mapping_rule,
                    }
                    for s in sorted(m.schedules, key=lambda s: s.time_of_day)
                ],
            }
        )
    if it.item_type == ItemType.FOLLOW_UP and it.follow_up and (not flagged or reviewer):
        f = it.follow_up
        payload.update(
            {
                "scheduled_date": f.scheduled_date.isoformat() if f.scheduled_date else None,
                "scheduled_time": f.scheduled_time.strftime("%H:%M") if f.scheduled_time else None,
                "relative_text": f.relative_text,
                "with_whom": safe_decrypt_text(f.with_whom) or None,
                "location": f.location,
                "purpose": safe_decrypt_text(f.purpose) or None,
            }
        )
    if it.instruction:
        payload["urgency"] = it.instruction.urgency.value if it.instruction.urgency else None
    return payload


def _page_numbers(db: Session, doc: DischargeDocument) -> dict:
    return {p.id: p.page_number for p in db.scalars(select(DocumentPage).where(DocumentPage.document_id == doc.id)).all()}


def build_plan(db: Session, doc: DischargeDocument) -> dict[str, Any]:
    """Patient-facing recovery plan."""
    pages = _page_numbers(db, doc)
    items = db.scalars(
        select(ExtractedItem).where(ExtractedItem.document_id == doc.id).order_by(ExtractedItem.display_order.asc())
    ).all()

    sections: dict[str, list[dict[str, Any]]] = {
        "summary": [],
        "medications": [],
        "follow_ups": [],
        "precautions": [],
        "diet": [],
        "activity": [],
        "other": [],
        "warning_signs": [],
        "unclear_items": [],
    }
    jargon: set[str] = set()
    for it in items:
        if it.status == ItemStatus.NOT_APPLICABLE:
            continue
        payload = item_payload(it, pages)
        if it.status == ItemStatus.FLAGGED:
            sections["unclear_items"].append(payload)
            continue
        jargon.update(jargon_terms(payload["original_text"]))
        t = it.item_type
        if t in {ItemType.DIAGNOSIS, ItemType.SUMMARY}:
            sections["summary"].append(payload)
        elif t == ItemType.MEDICATION:
            sections["medications"].append(payload)
        elif t == ItemType.FOLLOW_UP:
            sections["follow_ups"].append(payload)
        elif t == ItemType.WARNING_SIGN:
            payload["urgency"] = payload.get("urgency") or "contact_doctor"
            sections["warning_signs"].append(payload)
        elif t == ItemType.PRECAUTION:
            sections["precautions"].append(payload)
        elif t == ItemType.DIET:
            sections["diet"].append(payload)
        elif t == ItemType.ACTIVITY:
            sections["activity"].append(payload)
        else:
            sections["other"].append(payload)

    # Daily schedule grouped by time slot
    slots: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for med in sections["medications"]:
        for s in med.get("schedules", []):
            slots.setdefault((s["time_of_day"], s["slot_label"]), []).append(
                {
                    "item_id": med["id"],
                    "name": med.get("name"),
                    "strength": med.get("strength"),
                    "dose": med.get("dose"),
                    "timing_notes": med.get("timing_notes"),
                    "duration_text": med.get("duration_text"),
                }
            )
    schedule = [
        {"time": t, "slot_label": label, "medications": meds}
        for (t, label), meds in sorted(slots.items(), key=lambda kv: (kv[0][0], _SLOT_ORDER.get(kv[0][1], 9)))
    ]
    as_needed = [m for m in sections["medications"] if not m.get("schedules")]

    reminders = db.scalars(select(Reminder).where(Reminder.document_id == doc.id).order_by(Reminder.fire_at)).all()
    verified_count = sum(1 for it in items if it.status in {ItemStatus.VERIFIED, ItemStatus.CORRECTED})
    return {
        "document": document_summary(db, doc),
        "engine": engine_info(db, doc),
        "disclaimer": DISCLAIMER,
        "unclear_text": UNCLEAR_TEXT,
        **sections,
        "schedule": schedule,
        "as_needed_medications": as_needed,
        "reminders": [
            {
                "id": str(r.id),
                "reminder_type": r.reminder_type.value,
                "fire_at": r.fire_at.isoformat(),
                "status": r.status.value,
                "recurrence": r.recurrence,
            }
            for r in reminders
        ],
        "stats": {
            "total_items": len(items),
            "verified_items": verified_count,
            "unclear_items": len(sections["unclear_items"]),
            "medications": len(sections["medications"]),
            "follow_ups": len(sections["follow_ups"]),
            "warning_signs": len(sections["warning_signs"]),
            "terms_explained": sorted(jargon),
        },
    }


def build_review_view(db: Session, doc: DischargeDocument) -> dict[str, Any]:
    """Reviewer view: every item (including flagged), its flags and source spans."""
    pages = _page_numbers(db, doc)
    items = db.scalars(
        select(ExtractedItem).where(ExtractedItem.document_id == doc.id).order_by(ExtractedItem.display_order.asc())
    ).all()
    flags = db.scalars(select(ReviewFlag).where(ReviewFlag.document_id == doc.id).order_by(ReviewFlag.created_at)).all()
    flags_by_item: dict[str, list[dict[str, Any]]] = {}
    doc_flags: list[dict[str, Any]] = []
    for f in flags:
        fp = {
            "id": str(f.id),
            "item_id": str(f.item_id) if f.item_id else None,
            "flag_type": f.flag_type.value,
            "detail": f.detail,
            "status": f.status.value,
            "raised_by": f.raised_by.value,
        }
        if f.item_id:
            flags_by_item.setdefault(str(f.item_id), []).append(fp)
        else:
            doc_flags.append(fp)
    out_items = []
    for it in items:
        p = item_payload(it, pages, reviewer=True)
        p["flags"] = flags_by_item.get(str(it.id), [])
        out_items.append(p)
    return {
        "document": document_summary(db, doc, include_patient=True),
        "engine": engine_info(db, doc),
        "items": out_items,
        "document_flags": doc_flags,
        "open_flags": sum(1 for f in flags if f.status == FlagStatus.OPEN),
        "pages": sorted(pages.values()),
    }
