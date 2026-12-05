"""Professional review: verified doctors resolve flags and approve documents."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import (
    active_memberships,
    doctor_can_review,
    get_current_user,
    require_verified_doctor,
)
from app.core.errors import api_error
from app.db.base import (
    DocumentStatus,
    FlagStatus,
    ItemStatus,
    ReviewAction,
    now,
)
from app.db.models import (
    DischargeDocument,
    DocumentPage,
    ExtractedItem,
    Hospital,
    PatientProfile,
    Review,
    ReviewFlag,
    SourceSpan,
    User,
)
from app.db.session import get_db
from app.pipeline.orchestrator import publish
from app.schemas import (
    DocumentOut,
    FlagOut,
    PageImageOut,
    ResolveFlagRequest,
    ReviewQueueOut,
    SourceSpanOut,
)
from app.services.audit import audit

router = APIRouter(tags=["review"])


def _reviewable_document(db: Session, doctor: User, document_id: str) -> DischargeDocument:
    doc = db.get(DischargeDocument, document_id)
    if doc is None or doc.deleted_at is not None:
        raise api_error(404, "not_found", "Document not found.")
    if not doctor_can_review(doctor, db, doc):
        raise api_error(403, "forbidden", "You are not a verified reviewer for this hospital.")
    return doc


def _flag_out(db: Session, flag: ReviewFlag) -> FlagOut:
    item = db.get(ExtractedItem, flag.item_id) if flag.item_id else None
    source = None
    preview = None
    if item and item.spans:
        span: SourceSpan = item.spans[0]
        page = db.get(DocumentPage, span.page_id)
        if page:
            source = SourceSpanOut(
                page_number=page.page_number,
                char_start=span.char_start,
                char_end=span.char_end,
                quoted_text=span.quoted_text,
            )
            start = max(0, span.char_start - 80)
            preview = page.text[start : span.char_end + 80]
    return FlagOut(
        id=flag.id,
        document_id=flag.document_id,
        item_id=flag.item_id,
        flag_type=flag.flag_type,
        detail=flag.detail,
        status=flag.status,
        item_text=item.effective_text if item else None,
        item_type=item.item_type if item else None,
        source=source,
        page_preview=preview,
    )


def _doc_out(db: Session, doc: DischargeDocument) -> DocumentOut:
    hospital = db.get(Hospital, doc.hospital_id) if doc.hospital_id else None
    open_flags = (
        db.query(ReviewFlag)
        .filter(ReviewFlag.document_id == doc.id, ReviewFlag.status == "open")
        .count()
    )
    return DocumentOut(
        id=doc.id,
        filename=doc.original_filename,
        mime_type=doc.mime_type,
        status=doc.status,
        status_reason=doc.status_reason,
        page_count=doc.page_count,
        created_at=doc.created_at.isoformat() if doc.created_at else None,
        hospital=hospital.name if hospital else None,
        open_flags=open_flags,
    )


@router.get("/review/queue")
def review_queue(doctor: User = Depends(require_verified_doctor), db: Session = Depends(get_db)):
    hospital_ids = [h.id for _, h in active_memberships(doctor, db)]
    if not hospital_ids:
        return {"documents": []}
    docs = (
        db.query(DischargeDocument)
        .filter(
            DischargeDocument.hospital_id.in_(hospital_ids),
            DischargeDocument.status.in_(
                [DocumentStatus.NEEDS_REVIEW, DocumentStatus.VERIFIED, DocumentStatus.PUBLISHED]
            ),
            DischargeDocument.deleted_at.is_(None),
        )
        .order_by(DischargeDocument.created_at.desc())
        .all()
    )
    result = []
    for doc in docs:
        patient = db.get(PatientProfile, doc.patient_id)
        patient_label = " ".join(filter(None, [(patient.user.full_name if patient and patient.user else None)]))
        result.append(
            {
                **_doc_out(db, doc).model_dump(),
                "open_flags": db.query(ReviewFlag)
                .filter(ReviewFlag.document_id == doc.id, ReviewFlag.status == "open")
                .count(),
                "patient_name": patient_label or "Patient",
            }
        )
    return {"documents": result}


@router.get("/documents/{document_id}/review", response_model=ReviewQueueOut)
def document_review(
    document_id: str, doctor: User = Depends(require_verified_doctor), db: Session = Depends(get_db)
):
    doc = _reviewable_document(db, doctor, document_id)
    flags = (
        db.query(ReviewFlag)
        .filter(ReviewFlag.document_id == doc.id)
        .order_by(ReviewFlag.status.desc(), ReviewFlag.created_at)
        .all()
    )
    return ReviewQueueOut(flags=[_flag_out(db, f) for f in flags], document_id=doc.id, document=_doc_out(db, doc))


@router.post("/flags/{flag_id}/resolve")
def resolve_flag(
    flag_id: str,
    payload: ResolveFlagRequest,
    doctor: User = Depends(require_verified_doctor),
    db: Session = Depends(get_db),
):
    flag = db.get(ReviewFlag, flag_id)
    if flag is None:
        raise api_error(404, "not_found", "Review flag not found.")
    doc = _reviewable_document(db, doctor, flag.document_id)
    if payload.action not in {ReviewAction.CONFIRM, ReviewAction.CORRECT, ReviewAction.NOT_APPLICABLE}:
        raise api_error(422, "invalid_action", "Action must be confirm, correct or not_applicable.")
    if payload.action == ReviewAction.CORRECT and not (
        payload.corrected_text or payload.corrected_fields
    ):
        raise api_error(422, "missing_correction", "Provide the corrected text or fields.")

    item = db.get(ExtractedItem, flag.item_id) if flag.item_id else None
    previous = {
        "flag_type": flag.flag_type,
        "item_status": item.status if item else None,
        "text": item.effective_text if item else None,
    }
    new_value: dict = {"action": payload.action}
    if item is not None:
        if payload.action == ReviewAction.CONFIRM:
            item.status = ItemStatus.VERIFIED
        elif payload.action == ReviewAction.CORRECT:
            item.corrected_text = payload.corrected_text or item.corrected_text
            if payload.corrected_text:
                item.simplified_text = payload.corrected_text
            if payload.corrected_fields and item.medication:
                med = item.medication
                for field, value in payload.corrected_fields.items():
                    if hasattr(med, field) and value is not None:
                        setattr(med, field, value)
            item.status = ItemStatus.CORRECTED
            new_value["corrected_text"] = payload.corrected_text
            new_value["corrected_fields"] = payload.corrected_fields
        else:
            item.status = ItemStatus.NOT_APPLICABLE

    flag.status = FlagStatus.DISMISSED if payload.action == ReviewAction.NOT_APPLICABLE else FlagStatus.RESOLVED
    flag.resolved_at = now()
    db.add(
        Review(
            flag_id=flag.id,
            item_id=flag.item_id,
            document_id=doc.id,
            reviewer_id=doctor.id,
            action=payload.action,
            previous_value=previous,
            new_value=new_value,
            comment=payload.comment,
        )
    )
    db.flush()

    remaining = (
        db.query(ReviewFlag)
        .filter(ReviewFlag.document_id == doc.id, ReviewFlag.status == FlagStatus.OPEN)
        .count()
    )
    if remaining == 0 and doc.status == DocumentStatus.NEEDS_REVIEW:
        doc.status = DocumentStatus.VERIFIED
        doc.status_reason = None
        _auto_publish_if_allowed(db, doc)
    audit(
        db,
        action=f"review.{payload.action}",
        actor_user_id=doctor.id,
        entity_type="review_flag",
        entity_id=flag.id,
        details={"document_id": doc.id},
    )
    return {
        "ok": True,
        "remaining_flags": remaining,
        "document_status": doc.status,
        **{"item_status": item.status if item else None},
    }


def _auto_publish_if_allowed(db: Session, doc: DischargeDocument) -> None:
    hospital = db.get(Hospital, doc.hospital_id) if doc.hospital_id else None
    if hospital is None or not hospital.requires_doctor_signoff:
        # Verified documents without sign-off may be published automatically.
        if doc.status == DocumentStatus.VERIFIED:
            publish(db, doc)


@router.post("/documents/{document_id}/approve", response_model=DocumentOut)
def approve_document(
    document_id: str, doctor: User = Depends(require_verified_doctor), db: Session = Depends(get_db)
):
    doc = _reviewable_document(db, doctor, document_id)
    open_flags = (
        db.query(ReviewFlag)
        .filter(ReviewFlag.document_id == doc.id, ReviewFlag.status == FlagStatus.OPEN)
        .count()
    )
    if open_flags:
        raise api_error(409, "open_flags", "Resolve all review flags before approving this document.")
    if doc.status not in {DocumentStatus.VERIFIED, DocumentStatus.NEEDS_REVIEW}:
        raise api_error(409, "invalid_state", "This document cannot be approved in its current state.")
    doc.approved_by = doctor.id
    doc.approved_at = now()
    publish(db, doc)
    db.add(
        Review(
            flag_id=None,
            item_id=None,
            document_id=doc.id,
            reviewer_id=doctor.id,
            action=ReviewAction.APPROVE_DOCUMENT,
        )
    )
    audit(
        db,
        action="document.approve",
        actor_user_id=doctor.id,
        entity_type="discharge_document",
        entity_id=doc.id,
    )
    return _doc_out(db, doc)


@router.get("/documents/{document_id}/pages/{page_number}/review", response_model=PageImageOut)
def review_page_image(
    document_id: str,
    page_number: int,
    doctor: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    doc = _reviewable_document(db, doctor, document_id)
    page = (
        db.query(DocumentPage)
        .filter(DocumentPage.document_id == doc.id, DocumentPage.page_number == page_number)
        .first()
    )
    if page is None:
        raise api_error(404, "not_found", "Page not found.")
    data_url = None
    if page.image_storage_key:
        import base64

        from app.services.storage import read_page_image

        try:
            data_url = "data:image/png;base64," + base64.b64encode(
                read_page_image(page.image_storage_key)
            ).decode()
        except Exception:
            data_url = None
    return PageImageOut(
        page_number=page.page_number,
        extraction_method=page.extraction_method,
        mean_confidence=page.mean_confidence,
        text=page.text,
        words=page.words or [],
        image_data_url=data_url,
    )
