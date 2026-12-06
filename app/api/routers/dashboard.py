from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.api.deps import get_client_ip, get_current_user
from app.core.permissions import assert_can_view_document
from app.db.models.documents import DischargeDocument
from app.db.models.identity import User
from app.db.session import get_db
from app.services.audit import record_audit
from app.services.plan_builder import build_plan

router = APIRouter(tags=["dashboard"])


@router.get("/documents/{document_id}/plan")
def get_recovery_plan(
    document_id: uuid.UUID,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Recovery plan: summary, daily schedule, follow-ups, precautions, warning signs, unclear items."""
    doc = db.get(DischargeDocument, document_id)
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    assert_can_view_document(db, user, doc)
    plan = build_plan(db, doc)
    record_audit(
        db,
        action="document.plan_view",
        entity_type="discharge_document",
        entity_id=doc.id,
        actor_user_id=user.id,
        ip_address=get_client_ip(request),
    )
    db.commit()
    return plan
