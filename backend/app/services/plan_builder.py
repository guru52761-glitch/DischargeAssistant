"""Builds the patient recovery plan from verified, traceable items only
(ARCHITECTURE.md §5.3). Warning signs are always first."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.db.base import ItemStatus
from app.db.models import (
    DischargeDocument,
    DocumentPage,
    ExtractedItem,
    ReviewFlag,
    SourceSpan,
)

VISIBLE_STATUSES = {ItemStatus.VERIFIED, ItemStatus.CORRECTED}


def _span_payload(db: Session, item: ExtractedItem) -> dict | None:
    if not item.spans:
        return None
    span: SourceSpan = item.spans[0]
    page = db.get(DocumentPage, span.page_id)
    return {
        "page_number": page.page_number if page else None,
        "char_start": span.char_start,
        "char_end": span.char_end,
        "quoted_text": span.quoted_text,
    }


def _item_payload(db: Session, item: ExtractedItem, include_unverified: bool = False) -> dict:
    med = item.medication
    medication = None
    if item.item_type == "medication" and med is not None:
        medication = {
            "name": med.name,
            "strength": med.strength,
            "dose": med.dose,
            "route": med.route,
            "frequency_text": med.frequency_text,
            "frequency_code": med.frequency_code,
            "timing_notes": med.timing_notes,
            "with_food": med.with_food,
            "duration_text": med.duration_text,
            "duration_days": med.duration_days,
            "start_date": med.start_date.isoformat() if med.start_date else None,
            "end_date": med.end_date.isoformat() if med.end_date else None,
            "schedule": [
                {
                    "time": s.time_of_day.strftime("%H:%M"),
                    "slot": s.slot_label,
                    "rule": s.mapping_rule,
                }
                for s in sorted(med.schedules, key=lambda s: s.time_of_day)
            ],
        }
    follow_up = None
    if item.follow_up is not None:
        follow_up = {
            "with_whom": item.follow_up.with_whom,
            "scheduled_date": item.follow_up.scheduled_date.isoformat()
            if item.follow_up.scheduled_date
            else None,
            "relative_text": item.follow_up.relative_text,
            "purpose": item.follow_up.purpose,
            "location": item.follow_up.location,
        }
    open_flags = [
        {"id": f.id, "flag_type": f.flag_type, "detail": f.detail}
        for f in item.flags
        if f.status == ItemStatus.PENDING or getattr(f, "status", None) == "open"
    ]
    return {
        "id": item.id,
        "type": item.item_type,
        "text": item.effective_text,
        "raw_text": item.raw_text,
        "simplified_text": item.simplified_text,
        "status": item.status,
        "confidence": item.confidence,
        "urgency": item.instruction.urgency if item.instruction else None,
        "source": _span_payload(db, item),
        "medication": medication,
        "follow_up": follow_up,
        "flags": open_flags,
    }


def build_plan(db: Session, document: DischargeDocument, include_unverified: bool = False) -> dict:
    items = (
        db.query(ExtractedItem)
        .filter(ExtractedItem.document_id == document.id)
        .order_by(ExtractedItem.display_order)
        .all()
    )
    visible: list[ExtractedItem] = []
    unclear: list[dict] = []
    for item in items:
        if item.status in VISIBLE_STATUSES:
            visible.append(item)
        elif include_unverified and item.status == ItemStatus.FLAGGED:
            unclear.append(
                {
                    "id": item.id,
                    "type": item.item_type,
                    "label": _unclear_label(item),
                    "flags": [
                        {"flag_type": f.flag_type, "detail": f.detail}
                        for f in item.flags
                        if f.status == "open"
                    ],
                }
            )

    payloads = [_item_payload(db, item) for item in visible]
    medications = [p for p in payloads if p["type"] == "medication"]
    follow_ups = [p for p in payloads if p["type"] == "follow_up"]
    warning_signs = [p for p in payloads if p["type"] == "warning_sign"]
    precautions = [p for p in payloads if p["type"] == "precaution"]
    diet = [p for p in payloads if p["type"] == "diet"]
    activity = [p for p in payloads if p["type"] == "activity"]
    summary = [p for p in payloads if p["type"] in {"summary", "diagnosis", "other"}]

    # Today's schedule, flattened for the dashboard
    today_schedule = []
    for med in medications:
        for slot in med["medication"]["schedule"]:
            today_schedule.append(
                {
                    "time": slot["time"],
                    "slot": slot["slot"],
                    "item_id": med["id"],
                    "name": med["medication"]["name"],
                    "dose": med["medication"]["dose"] or med["medication"]["strength"],
                    "text": med["text"],
                    "rule": slot["rule"],
                }
            )
    today_schedule.sort(key=lambda s: s["time"])

    open_flag_rows = (
        db.query(ReviewFlag)
        .filter(ReviewFlag.document_id == document.id, ReviewFlag.status == "open")
        .all()
    )

    return {
        "document": {
            "id": document.id,
            "filename": document.original_filename,
            "status": document.status,
            "page_count": document.page_count,
            "discharge_date": document.discharge_date.isoformat() if document.discharge_date else None,
            "published_at": document.published_at.isoformat() if document.published_at else None,
            "created_at": document.created_at.isoformat() if document.created_at else None,
            "hospital": _hospital_name(db, document),
        },
        "warning_signs": warning_signs,
        "today_schedule": today_schedule,
        "medications": medications,
        "follow_ups": follow_ups,
        "precautions": precautions,
        "diet": diet,
        "activity": activity,
        "summary": summary,
        "unclear": unclear,
        "open_flags": [
            {"id": f.id, "item_id": f.item_id, "flag_type": f.flag_type, "detail": f.detail}
            for f in open_flag_rows
        ],
        "disclaimer": "This assistant explains your discharge document. It does not replace your doctor.",
    }


def _unclear_label(item: ExtractedItem) -> str:
    if item.item_type == "medication" and item.medication:
        return f"Details for {item.medication.name} are unclear"
    if item.item_type == "follow_up":
        return "A follow-up detail is unclear"
    return "This detail is unclear in your document"


def _hospital_name(db: Session, document: DischargeDocument) -> str | None:
    if not document.hospital_id:
        return None
    from app.db.models import Hospital

    hospital = db.get(Hospital, document.hospital_id)
    return hospital.name if hospital else None
