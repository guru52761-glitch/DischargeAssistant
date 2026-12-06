from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_client_ip, require_role
from app.core.encryption import get_encryptor
from app.core.permissions import (
    assert_can_review_document,
    get_active_verified_hospital_ids,
    is_verified_doctor,
)
from app.db.models.documents import DischargeDocument
from app.db.models.enums import (
    DocumentStatus,
    FlagStatus,
    FlagType,
    ItemStatus,
    ReviewAction,
    UserRole,
)
from app.db.models.identity import User
from app.db.models.pipeline import ExtractedItem, Review, ReviewFlag
from app.db.session import get_db
from app.pipeline.orchestrator import create_reminders_for_document
from app.services.audit import record_audit
from app.services.plan_builder import build_review_view, document_summary

router = APIRouter(tags=["review"])


class ReviewFlagResponse(BaseModel):
    id: uuid.UUID
    item_id: uuid.UUID | None
    document_id: uuid.UUID
    flag_type: FlagType
    detail: str
    status: FlagStatus
    raw_text: str | None = None
    simplified_text: str | None = None


class ResolveFlagRequest(BaseModel):
    action: ReviewAction
    corrected_text: str | None = None
    comment: str | None = None


@router.get("/review/queue")
def list_review_queue(
    user: User = Depends(require_role(UserRole.DOCTOR)),
    db: Session = Depends(get_db),
) -> list[dict]:
    if not is_verified_doctor(db, user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your doctor verification is pending. A platform admin must approve it before you can review.",
        )
    h_ids = get_active_verified_hospital_ids(db, user)
    if not h_ids:
        return []
    docs = db.scalars(
        select(DischargeDocument)
        .where(
            DischargeDocument.hospital_id.in_(h_ids),
            DischargeDocument.status.in_([DocumentStatus.NEEDS_REVIEW, DocumentStatus.VERIFIED]),
            DischargeDocument.deleted_at.is_(None),
        )
        .order_by(DischargeDocument.created_at.asc())
    ).all()
    return [document_summary(db, d, include_patient=True) for d in docs]


@router.get("/review/documents/{document_id}")
def get_review_view(
    document_id: uuid.UUID,
    request: Request,
    user: User = Depends(require_role(UserRole.DOCTOR)),
    db: Session = Depends(get_db),
) -> dict:
    doc = db.get(DischargeDocument, document_id)
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    assert_can_review_document(db, user, doc)
    view = build_review_view(db, doc)
    record_audit(
        db,
        action="document.review_view",
        entity_type="discharge_document",
        entity_id=doc.id,
        actor_user_id=user.id,
        ip_address=get_client_ip(request),
    )
    db.commit()
    return view


@router.get("/documents/{document_id}/flags", response_model=list[ReviewFlagResponse])
def get_document_flags(
    document_id: uuid.UUID,
    user: User = Depends(require_role(UserRole.DOCTOR)),
    db: Session = Depends(get_db),
) -> list[ReviewFlagResponse]:
    doc = db.get(DischargeDocument, document_id)
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    assert_can_review_document(db, user, doc)

    enc = get_encryptor()
    flags = db.scalars(select(ReviewFlag).where(ReviewFlag.document_id == doc.id)).all()
    results: list[ReviewFlagResponse] = []
    for f in flags:
        item = db.get(ExtractedItem, f.item_id) if f.item_id else None
        results.append(
            ReviewFlagResponse(
                id=f.id,
                item_id=f.item_id,
                document_id=f.document_id,
                flag_type=f.flag_type,
                detail=f.detail,
                status=f.status,
                raw_text=enc.decrypt_text(item.raw_text) if item else None,
                simplified_text=enc.decrypt_text(item.simplified_text) if item and item.simplified_text else None,
            )
        )
    return results


@router.post("/flags/{flag_id}/resolve")
def resolve_flag(
    flag_id: uuid.UUID,
    body: ResolveFlagRequest,
    request: Request,
    user: User = Depends(require_role(UserRole.DOCTOR)),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    flag = db.get(ReviewFlag, flag_id)
    if not flag:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Flag not found")
    doc = db.get(DischargeDocument, flag.document_id)
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    assert_can_review_document(db, user, doc)

    enc = get_encryptor()
    if flag.item_id:
        item = db.get(ExtractedItem, flag.item_id)
        if item:
            prev = {"status": item.status.value}
            if body.action == ReviewAction.CONFIRM:
                item.status = ItemStatus.VERIFIED
            elif body.action == ReviewAction.CORRECT:
                if not body.corrected_text or not body.corrected_text.strip():
                    raise HTTPException(status_code=400, detail="Enter the corrected text before saving a correction.")
                item.corrected_text = enc.encrypt_text(body.corrected_text)
                item.status = ItemStatus.CORRECTED
            elif body.action == ReviewAction.NOT_APPLICABLE:
                item.status = ItemStatus.NOT_APPLICABLE

            db.add(
                Review(
                    flag_id=flag.id,
                    item_id=item.id,
                    reviewer_id=user.id,
                    action=body.action,
                    previous_value=prev,
                    new_value={"status": item.status.value},
                    comment=enc.encrypt_text(body.comment) if body.comment else None,
                )
            )

    flag.status = FlagStatus.DISMISSED if body.action == ReviewAction.NOT_APPLICABLE else FlagStatus.RESOLVED

    # Check if any open flags remain
    open_flags = db.scalars(
        select(ReviewFlag).where(ReviewFlag.document_id == doc.id, ReviewFlag.status == FlagStatus.OPEN)
    ).all()
    if not open_flags and doc.status == DocumentStatus.NEEDS_REVIEW:
        doc.status = DocumentStatus.VERIFIED

    record_audit(
        db,
        action="flag.resolve",
        entity_type="review_flag",
        entity_id=flag.id,
        actor_user_id=user.id,
        ip_address=get_client_ip(request),
        details={"action": body.action.value, "document_id": str(doc.id)},
    )
    db.commit()
    return {"status": flag.status.value, "document_status": doc.status.value}


@router.post("/documents/{document_id}/approve")
def approve_document(
    document_id: uuid.UUID,
    request: Request,
    user: User = Depends(require_role(UserRole.DOCTOR)),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    doc = db.get(DischargeDocument, document_id)
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    assert_can_review_document(db, user, doc)

    open_flags = db.scalars(
        select(ReviewFlag).where(ReviewFlag.document_id == doc.id, ReviewFlag.status == FlagStatus.OPEN)
    ).all()
    if open_flags:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Resolve all open flags before approving the document",
        )

    now = datetime.now(timezone.utc)
    doc.approved_by = user.id
    doc.approved_at = now
    doc.published_at = now
    doc.status = DocumentStatus.PUBLISHED
    db.flush()
    create_reminders_for_document(db, doc)

    record_audit(
        db,
        action="document.approve",
        entity_type="discharge_document",
        entity_id=doc.id,
        actor_user_id=user.id,
        ip_address=get_client_ip(request),
    )
    db.commit()
    return {"status": doc.status.value}


@router.post("/review/items/{item_id}/resolve")
def resolve_item(
    item_id: uuid.UUID,
    body: ResolveFlagRequest,
    request: Request,
    user: User = Depends(require_role(UserRole.DOCTOR)),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    """Resolve every open flag on one item with a single reviewer action
    (confirm / correct / not applicable)."""
    item = db.get(ExtractedItem, item_id)
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Item not found")
    doc = db.get(DischargeDocument, item.document_id)
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    assert_can_review_document(db, user, doc)
    if body.action == ReviewAction.APPROVE_DOCUMENT:
        raise HTTPException(status_code=400, detail="Use the approve endpoint to approve the document.")

    enc = get_encryptor()
    prev = {"status": item.status.value}
    if body.action == ReviewAction.CONFIRM:
        item.status = ItemStatus.VERIFIED
    elif body.action == ReviewAction.CORRECT:
        if not body.corrected_text or not body.corrected_text.strip():
            raise HTTPException(status_code=400, detail="Enter the corrected text before saving a correction.")
        item.corrected_text = enc.encrypt_text(body.corrected_text.strip())
        item.status = ItemStatus.CORRECTED
    elif body.action == ReviewAction.NOT_APPLICABLE:
        item.status = ItemStatus.NOT_APPLICABLE

    open_item_flags = db.scalars(
        select(ReviewFlag).where(ReviewFlag.item_id == item.id, ReviewFlag.status == FlagStatus.OPEN)
    ).all()
    for flag in open_item_flags:
        flag.status = FlagStatus.DISMISSED if body.action == ReviewAction.NOT_APPLICABLE else FlagStatus.RESOLVED
    db.add(
        Review(
            flag_id=open_item_flags[0].id if open_item_flags else None,
            item_id=item.id,
            reviewer_id=user.id,
            action=body.action,
            previous_value=prev,
            new_value={"status": item.status.value},
            comment=enc.encrypt_text(body.comment) if body.comment else None,
        )
    )
    db.flush()
    remaining = db.scalars(
        select(ReviewFlag).where(ReviewFlag.document_id == doc.id, ReviewFlag.status == FlagStatus.OPEN)
    ).all()
    if not remaining and doc.status == DocumentStatus.NEEDS_REVIEW:
        doc.status = DocumentStatus.VERIFIED
    record_audit(
        db,
        action="item.review",
        entity_type="extracted_item",
        entity_id=item.id,
        actor_user_id=user.id,
        ip_address=get_client_ip(request),
        details={"action": body.action.value, "document_id": str(doc.id), "flags_closed": len(open_item_flags)},
    )
    db.commit()
    return {"item_status": item.status.value, "document_status": doc.status.value}
