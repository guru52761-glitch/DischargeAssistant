"""Web Push subscriptions and a dev trigger for reminder delivery."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_or_create_patient_profile
from app.core.config import settings
from app.core.errors import api_error
from app.core.logging import get_logger
from app.db.models import PushSubscription, Reminder, User
from app.db.session import get_db
from app.schemas import PushSubscriptionIn
from app.services.audit import audit

router = APIRouter(prefix="/push", tags=["push"])
logger = get_logger("push")


@router.get("/vapid-key")
def vapid_key():
    return {"public_key": settings.vapid_public_key, "enabled": bool(settings.vapid_public_key)}


@router.post("/subscriptions", status_code=201)
def subscribe(
    payload: PushSubscriptionIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    if not payload.endpoint or "p256dh" not in payload.keys or "auth" not in payload.keys:
        raise api_error(422, "invalid_subscription", "A push endpoint and keys are required.")
    existing = db.query(PushSubscription).filter(PushSubscription.endpoint == payload.endpoint).first()
    if existing is None:
        sub = PushSubscription(
            user_id=user.id,
            endpoint=payload.endpoint,
            p256dh=payload.keys["p256dh"],
            auth=payload.keys["auth"],
        )
        db.add(sub)
        db.flush()
    else:
        sub = existing
        sub.user_id = user.id
        sub.revoked_at = None
    audit(db, action="push.subscribe", actor_user_id=user.id)
    return {"id": sub.id}


@router.delete("/subscriptions/{subscription_id}")
def unsubscribe(
    subscription_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    sub = db.get(PushSubscription, subscription_id)
    if sub is None or sub.user_id != user.id:
        raise api_error(404, "not_found", "Subscription not found.")
    sub.revoked_at = datetime.now(UTC)
    return {"ok": True}


@router.post("/test")
def send_test_notification(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Records that a reminder was due and, when webpush is configured, would send.

    Payloads never contain PHI (SECURITY.md §6): the body is generic and the
    app shows details after an authenticated open.
    """
    profile = get_or_create_patient_profile(db, user)
    count = (
        db.query(PushSubscription)
        .filter(PushSubscription.user_id == user.id, PushSubscription.revoked_at.is_(None))
        .count()
    )
    due = (
        db.query(Reminder)
        .filter(
            Reminder.patient_id == profile.id,
            Reminder.status == "scheduled",
            Reminder.fire_at <= datetime.now(UTC),
        )
        .count()
    )
    logger.info("push.test subscriptions=%s due_reminders=%s", count, due)
    return {
        "subscriptions": count,
        "due_reminders": due,
        "configured": bool(settings.vapid_private_key),
        "message": "You have a reminder in Discharge Assistant." if due else "No reminders are due right now.",
    }
