from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.models.engagement import PushSubscription, Reminder
from app.db.models.enums import ReminderStatus
from app.db.models.identity import PatientProfile, User
from app.db.session import get_db

router = APIRouter(tags=["notifications"])


class PushSubscriptionRequest(BaseModel):
    endpoint: str
    p256dh: str
    auth: str


@router.post("/push/subscriptions", status_code=status.HTTP_201_CREATED)
def create_push_subscription(
    body: PushSubscriptionRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    existing = db.scalar(select(PushSubscription).where(PushSubscription.endpoint == body.endpoint))
    if existing:
        existing.p256dh = body.p256dh
        existing.auth = body.auth
        existing.revoked_at = None
        sub = existing
    else:
        sub = PushSubscription(
            user_id=user.id,
            endpoint=body.endpoint,
            p256dh=body.p256dh,
            auth=body.auth,
        )
        db.add(sub)
    db.commit()
    db.refresh(sub)
    return {"id": str(sub.id), "status": "subscribed"}


@router.delete("/push/subscriptions/{subscription_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_push_subscription(
    subscription_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    sub = db.get(PushSubscription, subscription_id)
    if not sub or sub.user_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subscription not found")
    sub.revoked_at = datetime.now(timezone.utc)
    db.commit()


@router.post("/reminders/{reminder_id}/ack")
def acknowledge_reminder(
    reminder_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    reminder = db.get(Reminder, reminder_id)
    if not reminder:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Reminder not found")
    profile = db.scalar(select(PatientProfile).where(PatientProfile.user_id == user.id))
    if not profile or reminder.patient_id != profile.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
    reminder.status = ReminderStatus.ACKNOWLEDGED
    db.commit()
    return {"status": reminder.status.value}
