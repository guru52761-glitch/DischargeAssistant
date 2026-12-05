"""Creates reminder rows for a published document (PHI-free push payloads)."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy.orm import Session

from app.db.models import (
    DischargeDocument,
    ExtractedItem,
    Medication,
    Reminder,
)


def create_reminders_for_document(db: Session, document: DischargeDocument, days_ahead: int = 14) -> int:
    """One reminder per medicine dose time for the next N days + follow-ups."""
    created = 0
    now = datetime.now(UTC)
    start_day = max(document.published_at.date(), date.today()) if document.published_at else date.today()

    reminders = (
        db.query(Reminder)
        .filter(Reminder.document_id == document.id, Reminder.status == "scheduled")
        .count()
    )
    if reminders:  # idempotent publishing
        return 0

    meds = (
        db.query(Medication, ExtractedItem)
        .join(ExtractedItem, ExtractedItem.id == Medication.item_id)
        .filter(ExtractedItem.document_id == document.id, ExtractedItem.status.in_(["verified", "corrected"]))
        .all()
    )
    for med, item in meds:
        end_date = med.end_date or (start_day + timedelta(days=days_ahead))
        for schedule in med.schedules:
            day = start_day
            while day <= end_date and day <= start_day + timedelta(days=days_ahead):
                fire_at = datetime.combine(day, schedule.time_of_day, tzinfo=UTC)
                if fire_at > now:
                    db.add(
                        Reminder(
                            document_id=document.id,
                            patient_id=document.patient_id,
                            reminder_type="medication",
                            source_item_id=item.id,
                            title="Medicine reminder",
                            body="You have a medicine reminder.",
                            fire_at=fire_at,
                            status="scheduled",
                        )
                    )
                    created += 1
                day += timedelta(days=1)

    from app.db.models import FollowUp

    follow_ups = (
        db.query(FollowUp)
        .join(ExtractedItem, ExtractedItem.id == FollowUp.item_id)
        .filter(
            ExtractedItem.document_id == document.id,
            ExtractedItem.status.in_(["verified", "corrected"]),
            FollowUp.scheduled_date.isnot(None),
        )
        .all()
    )
    for follow_up in follow_ups:
        fire_at = datetime.combine(follow_up.scheduled_date, time(8, 0), tzinfo=UTC)
        if fire_at > now:
            db.add(
                Reminder(
                    document_id=document.id,
                    patient_id=document.patient_id,
                    reminder_type="follow_up",
                    source_item_id=follow_up.item_id,
                    title="Follow-up reminder",
                    body="You have a follow-up appointment soon.",
                    fire_at=fire_at,
                    status="scheduled",
                )
            )
            created += 1
    return created
