"""Patient document endpoints: upload, list, status, plan, pages, delete."""

from __future__ import annotations

import threading

from fastapi import APIRouter, Depends, File, Form, UploadFile
from sqlalchemy.orm import Session

from app.api.deps import (
    get_current_user,
    get_or_create_patient_profile,
    patient_document_or_404,
    require_verified_email,
)
from app.core.config import settings
from app.core.errors import api_error
from app.core.logging import get_logger, log_event
from app.db.base import DocumentStatus, UserRole
from app.db.models import DischargeDocument, DocumentPage, ExtractedItem, Hospital, ReviewFlag, User
from app.db.session import get_db
from app.documents.pdf_text import open_pdf
from app.pipeline.orchestrator import enqueue, process_document_job
from app.schemas import DocumentOut, DocumentStatusOut, PageImageOut, PlanOut
from app.services.audit import audit
from app.services.plan_builder import build_plan
from app.services.storage import (
    sha256_hex,
    store_document_file,
)

logger = get_logger("documents")
router = APIRouter(tags=["documents"])

ALLOWED_MIME = {"application/pdf": b"%PDF", "image/jpeg": b"\xff\xd8\xff", "image/png": b"\x89PNG"}


def _start_processing(document_id: str) -> None:
    """Dev-friendly background processing: a thread + a queued job row.

    Production replaces this with the `pipeline.worker` process (SKIP LOCKED)."""
    enqueue(document_id)

    def _run():
        process_document_job(document_id)

    threading.Thread(target=_run, name=f"pipeline-{document_id[:8]}", daemon=True).start()


def _document_out(db: Session, doc: DischargeDocument) -> DocumentOut:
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
        published_at=doc.published_at.isoformat() if doc.published_at else None,
        hospital=hospital.name if hospital else None,
        open_flags=open_flags,
    )


@router.post("/documents", response_model=DocumentOut, status_code=201)
async def upload_document(
    file: UploadFile = File(...),
    hospital_id: str | None = Form(default=None),
    discharge_date: str | None = Form(default=None),
    user: User = Depends(require_verified_email),
    db: Session = Depends(get_db),
):
    if user.role != UserRole.PATIENT:
        raise api_error(403, "forbidden", "Only patient accounts upload to their own record here.")
    max_bytes = settings.max_upload_mb * 1024 * 1024
    data = await file.read()
    if not data:
        raise api_error(422, "empty_file", "The uploaded file is empty.")
    if len(data) > max_bytes:
        raise api_error(413, "file_too_large", f"Files must be under {settings.max_upload_mb} MB.")

    mime = (file.content_type or "").lower()
    if mime not in ALLOWED_MIME:
        raise api_error(415, "unsupported_type", "Upload a PDF, JPEG, or PNG file.")
    if not data.startswith(ALLOWED_MIME[mime]):
        raise api_error(415, "unsupported_type", "The file content does not match its type.")

    page_count = None
    if mime == "application/pdf":
        try:
            pdf = open_pdf(data)
            page_count = pdf.page_count
            pdf.close()
        except ValueError as exc:
            raise api_error(
                422, "unreadable_pdf", "This PDF could not be opened. Try re-exporting it."
            ) from exc
        if page_count > settings.max_pages:
            raise api_error(422, "too_many_pages", f"PDFs must have at most {settings.max_pages} pages.")

    profile = get_or_create_patient_profile(db, user)
    # A patient cannot claim an arbitrary hospital association: hospital-linked
    # documents are created by verified hospital staff (/hospital/documents).
    doc = DischargeDocument(
        patient_id=profile.id,
        hospital_id=None,
        uploaded_by=user.id,
        original_filename=(file.filename or "discharge.pdf")[:280],
        storage_key="pending",
        mime_type=mime,
        sha256=sha256_hex(data),
        page_count=page_count,
        status=DocumentStatus.UPLOADED,
    )
    if discharge_date:
        from datetime import date

        try:
            doc.discharge_date = date.fromisoformat(discharge_date)
        except ValueError:
            pass
    db.add(doc)
    db.flush()
    doc.storage_key = store_document_file(data, doc.id, doc.original_filename)
    audit(
        db,
        action="document.upload",
        actor_user_id=user.id,
        entity_type="discharge_document",
        entity_id=doc.id,
        ip_address=None,
    )
    db.commit()
    log_event(logger, "document.uploaded", document_id=doc.id, mime=mime, size=len(data))
    _start_processing(doc.id)
    db.refresh(doc)
    return _document_out(db, doc)


@router.get("/documents", response_model=list[DocumentOut])
def list_documents(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if user.role != UserRole.PATIENT:
        return []
    profile = get_or_create_patient_profile(db, user)
    docs = (
        db.query(DischargeDocument)
        .filter(
            DischargeDocument.patient_id == profile.id,
            DischargeDocument.deleted_at.is_(None),
            DischargeDocument.status != DocumentStatus.REJECTED,
        )
        .order_by(DischargeDocument.created_at.desc())
        .all()
    )
    return [_document_out(db, d) for d in docs]


@router.get("/documents/{document_id}", response_model=DocumentOut)
def get_document(document_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    doc = patient_document_or_404(db, user, document_id)
    return _document_out(db, doc)


@router.get("/documents/{document_id}/status", response_model=DocumentStatusOut)
def get_status(document_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    doc = patient_document_or_404(db, user, document_id)
    items = db.query(ExtractedItem).filter(ExtractedItem.document_id == doc.id).all()
    open_flags = (
        db.query(ReviewFlag)
        .filter(ReviewFlag.document_id == doc.id, ReviewFlag.status == "open")
        .count()
    )
    return DocumentStatusOut(
        id=doc.id,
        status=doc.status,
        status_reason=doc.status_reason,
        page_count=doc.page_count,
        open_flags=open_flags,
        item_count=len(items),
        verified_count=sum(1 for i in items if i.status in {"verified", "corrected"}),
    )


@router.get("/documents/{document_id}/plan", response_model=PlanOut)
def get_plan(document_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    doc = patient_document_or_404(db, user, document_id)
    if doc.status not in {
        DocumentStatus.PUBLISHED,
        DocumentStatus.VERIFIED,
        DocumentStatus.NEEDS_REVIEW,
    }:
        raise api_error(409, "not_ready", "This document is still being processed.")
    plan = build_plan(db, doc, include_unverified=True)
    audit(db, action="document.view_plan", actor_user_id=user.id, entity_type="discharge_document", entity_id=doc.id)
    return plan


@router.get("/documents/{document_id}/pages/{page_number}", response_model=PageImageOut)
def get_page(
    document_id: str,
    page_number: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    doc = patient_document_or_404(db, user, document_id)
    page = (
        db.query(DocumentPage)
        .filter(DocumentPage.document_id == doc.id, DocumentPage.page_number == page_number)
        .first()
    )
    if page is None:
        raise api_error(404, "not_found", "Page not found.")
    data_url = None
    if page.image_storage_key:
        from app.services.storage import read_page_image

        try:
            import base64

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


@router.delete("/documents/{document_id}")
def delete_document(document_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    doc = patient_document_or_404(db, user, document_id)
    from datetime import UTC, datetime

    doc.deleted_at = datetime.now(UTC)
    doc.status = DocumentStatus.ARCHIVED
    audit(db, action="document.delete", actor_user_id=user.id, entity_type="discharge_document", entity_id=doc.id)
    return {"ok": True}


@router.post("/documents/{document_id}/reprocess", response_model=DocumentOut)
def reprocess(document_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Re-run the pipeline on the stored file (dev-friendly, idempotent)."""
    doc = patient_document_or_404(db, user, document_id)
    from app.db.models import (
        AgentRun,
        PipelineJob,
        SourceSpan,
    )
    from app.db.models import (
        DocumentPage as Page,
    )
    from app.db.models import (
        ExtractedItem as Item,
    )
    from app.db.models import (
        ReviewFlag as Flag,
    )

    # Clear derived data for a clean re-run.
    db.query(Flag).filter(Flag.document_id == doc.id).delete()
    for item in db.query(Item).filter(Item.document_id == doc.id):
        db.query(SourceSpan).filter(SourceSpan.item_id == item.id).delete()
        db.delete(item)
    db.query(Page).filter(Page.document_id == doc.id).delete()
    db.query(AgentRun).filter(AgentRun.document_id == doc.id).delete()
    db.query(PipelineJob).filter(PipelineJob.document_id == doc.id).delete()
    doc.status = DocumentStatus.UPLOADED
    doc.status_reason = None
    db.commit()
    _start_processing(doc.id)
    db.refresh(doc)
    return _document_out(db, doc)
