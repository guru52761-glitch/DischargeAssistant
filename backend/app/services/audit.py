"""Append-only audit logging (DATABASE_SCHEMA.md §9). Details contain IDs only — no PHI."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.db.models import AuditLog


def audit(
    db: Session,
    *,
    action: str,
    actor_user_id: str | None = None,
    actor_type: str = "user",
    entity_type: str | None = None,
    entity_id: str | None = None,
    ip_address: str | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    db.add(
        AuditLog(
            action=action,
            actor_user_id=actor_user_id,
            actor_type=actor_type,
            entity_type=entity_type,
            entity_id=entity_id,
            ip_address=ip_address,
            details=details or {},
        )
    )
