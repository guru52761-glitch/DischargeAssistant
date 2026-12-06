from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    HTTPException,
    Request,
    Response,
    UploadFile,
    status,
)
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_client_ip, get_current_user, require_verified_email, staff_mfa_required
from app.core.config import get_settings
from app.core.encryption import get_encryptor, safe_decrypt_text
from app.core.permissions import (
    assert_can_view_document,
    get_active_verified_hospital_ids,
    is_verified_doctor,
)
from app.db.models.documents import DischargeDocument, DocumentPage
from app.db.models.enums import DocumentStatus, UserRole
from app.db.models.identity import PatientProfile, User
from app.db.models.pipeline import ExtractedItem
from app.db.session import get_db
from app.documents.pdf_text import ALLOWED_MIME_TYPES, MIN_TEXT_CHARS, detect_mime_type
from app.pipeline.orchestrator import enqueue_document_pipeline, run_pipeline_job
from app.schemas.documents import (
    DocumentStatusResponse,
    ExtractedItemResponse,
    SourceSpanResponse,
)
from app.services.audit import record_audit
from app.services.plan_builder import PROCESSING_STATES, document_summary
from app.services.storage import get_storage

router = APIRouter(prefix="/documents", tags=["documents"])


class TextDocumentRequest(BaseModel):
    text: str = Field(min_length=MIN_TEXT_CHARS, max_length=200_000)
    title: str | None = Field(default=None, max_length=200)
    hospital_id: uuid.UUID | None = None
    patient_email: str | None = None


def _resolve_target_patient(
    db: Session,
    user: User,
    hospital_id: uuid.UUID | None,
    patient_email: str | None,
    patient_id: uuid.UUID | None,
) -> tuple[uuid.UUID, uuid.UUID | None]:
    """Return (patient_profile_id, hospital_id) for an upload, enforcing RBAC (SECURITY.md §3)."""
    if user.role == UserRole.PATIENT:
        profile = db.scalar(select(PatientProfile).where(PatientProfile.user_id == user.id))
        if not profile:
            profile = PatientProfile(user_id=user.id)
            db.add(profile)
            db.flush()
        return profile.id, None  # patients cannot attach a hospital to self-uploads

    if user.role in {UserRole.DOCTOR, UserRole.HOSPITAL_ADMIN}:
        if staff_mfa_required(user) and user.mfa_secret is None:
            raise HTTPException(status_code=403, detail="Enable two-factor authentication before uploading for patients.")
        if user.role == UserRole.DOCTOR and not is_verified_doctor(db, user):
            raise HTTPException(status_code=403, detail="Your doctor verification must be approved before uploading.")
        verified_ids = get_active_verified_hospital_ids(db, user)
        if not hospital_id:
            if len(verified_ids) == 1:
                hospital_id = verified_ids[0]
            else:
                raise HTTPException(status_code=400, detail="Choose the hospital this document belongs to.")
        if hospital_id not in verified_ids:
            raise HTTPException(
                status_code=403,
                detail="You need an active membership in a verified hospital to upload for patients.",
            )
        profile = None
        if patient_email:
            patient_user = db.scalar(select(User).where(User.email == patient_email.strip().lower()))
            if not patient_user or patient_user.role != UserRole.PATIENT:
                raise HTTPException(
                    status_code=404,
                    detail="No patient account uses this email. Ask the patient to register first.",
                )
            profile = db.scalar(select(PatientProfile).where(PatientProfile.user_id == patient_user.id))
            if not profile:
                profile = PatientProfile(user_id=patient_user.id)
                db.add(profile)
                db.flush()
        elif patient_id:
            profile = db.get(PatientProfile, patient_id)
        if not profile:
            raise HTTPException(status_code=400, detail="Enter the patient's account email.")
        return profile.id, hospital_id

    raise HTTPException(status_code=403, detail="Your role cannot upload discharge documents.")


def _create_document(
    db: Session,
    request: Request,
    background_tasks: BackgroundTasks,
    user: User,
    *,
    data: bytes,
    mime_type: str,
    title: str,
    hospital_id: uuid.UUID | None,
    patient_email: str | None,
    patient_id: uuid.UUID | None,
) -> dict:
    target_patient_id, hospital_id = _resolve_target_patient(db, user, hospital_id, patient_email, patient_id)
    enc = get_encryptor()
    storage_key, sha256 = get_storage().save_encrypted(data, prefix="docs")
    doc = DischargeDocument(
        patient_id=target_patient_id,
        hospital_id=hospital_id,
        uploaded_by=user.id,
        original_filename=enc.encrypt_text(title[:200] or "Discharge document") or "",
        storage_key=storage_key,
        mime_type=mime_type,
        sha256=sha256,
        status=DocumentStatus.UPLOADED,
    )
    db.add(doc)
    db.flush()
    enqueue_document_pipeline(db, doc.id)
    record_audit(
        db,
        action="document.upload",
        entity_type="discharge_document",
        entity_id=doc.id,
        actor_user_id=user.id,
        ip_address=get_client_ip(request),
        details={"mime_type": mime_type, "hospital_linked": bool(hospital_id)},
    )
    db.commit()
    db.refresh(doc)
    # Run the five-agent pipeline in-process after the response (single-process dev).
    background_tasks.add_task(run_pipeline_job, doc.id)
    return document_summary(db, doc, include_patient=user.role != UserRole.PATIENT)


@router.post("", status_code=status.HTTP_201_CREATED)
async def upload_document(
    request: Request,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    hospital_id: uuid.UUID | None = Form(None),
    patient_id: uuid.UUID | None = Form(None),
    patient_email: str | None = Form(None),
    user: User = Depends(require_verified_email),
    db: Session = Depends(get_db),
) -> dict:
    settings = get_settings()
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="The uploaded file is empty.")
    if len(data) > settings.max_upload_mb * 1024 * 1024:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File exceeds the {settings.max_upload_mb} MB limit.",
        )
    detected_mime = detect_mime_type(data, file.filename or "")
    if not detected_mime or detected_mime not in ALLOWED_MIME_TYPES:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Unsupported file type. Upload a PDF, JPEG, PNG or TXT file.",
        )
    return _create_document(
        db,
        request,
        background_tasks,
        user,
        data=data,
        mime_type=detected_mime,
        title=file.filename or "Discharge document",
        hospital_id=hospital_id,
        patient_email=patient_email,
        patient_id=patient_id,
    )


@router.post("/text", status_code=status.HTTP_201_CREATED)
def submit_text_document(
    body: TextDocumentRequest,
    request: Request,
    background_tasks: BackgroundTasks,
    user: User = Depends(require_verified_email),
    db: Session = Depends(get_db),
) -> dict:
    """Create a document from pasted discharge-summary text."""
    text = body.text.replace("\r\n", "\n").replace("\r", "\n")
    if len(text.strip()) < MIN_TEXT_CHARS:
        raise HTTPException(status_code=400, detail="Paste the full discharge summary text.")
    return _create_document(
        db,
        request,
        background_tasks,
        user,
        data=text.encode("utf-8"),
        mime_type="text/plain",
        title=(body.title or "Pasted discharge summary").strip(),
        hospital_id=body.hospital_id,
        patient_email=body.patient_email,
        patient_id=None,
    )


@router.get("")
def list_documents(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    stmt = select(DischargeDocument).where(DischargeDocument.deleted_at.is_(None))
    include_patient = False
    if user.role == UserRole.PATIENT:
        profile = db.scalar(select(PatientProfile).where(PatientProfile.user_id == user.id))
        if not profile:
            return []
        stmt = stmt.where(DischargeDocument.patient_id == profile.id)
    elif user.role in {UserRole.DOCTOR, UserRole.HOSPITAL_ADMIN}:
        if user.role == UserRole.DOCTOR and not is_verified_doctor(db, user):
            return []
        h_ids = get_active_verified_hospital_ids(db, user)
        if not h_ids:
            return []
        stmt = stmt.where(DischargeDocument.hospital_id.in_(h_ids))
        include_patient = True
    else:
        raise HTTPException(status_code=403, detail="Platform admins do not access patient documents.")

    docs = db.scalars(stmt.order_by(DischargeDocument.created_at.desc())).all()
    return [document_summary(db, d, include_patient=include_patient) for d in docs]


def _get_viewable(db: Session, user: User, document_id: uuid.UUID) -> DischargeDocument:
    doc = db.get(DischargeDocument, document_id)
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    assert_can_view_document(db, user, doc)
    return doc


@router.get("/{document_id}/items", response_model=list[ExtractedItemResponse])
@router.get("/{document_id}", response_model=list[ExtractedItemResponse], include_in_schema=False)
def get_document_items(
    document_id: uuid.UUID,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ExtractedItemResponse]:
    doc = _get_viewable(db, user, document_id)
    pages_by_id = {p.id: p.page_number for p in doc.pages}
    items = db.scalars(
        select(ExtractedItem).where(ExtractedItem.document_id == doc.id).order_by(ExtractedItem.display_order.asc())
    ).all()
    record_audit(
        db,
        action="document.view",
        entity_type="discharge_document",
        entity_id=doc.id,
        actor_user_id=user.id,
        ip_address=get_client_ip(request),
    )
    db.commit()
    return [
        ExtractedItemResponse(
            id=it.id,
            item_type=it.item_type,
            raw_text=safe_decrypt_text(it.raw_text),
            simplified_text=safe_decrypt_text(it.simplified_text) or None,
            corrected_text=safe_decrypt_text(it.corrected_text) or None,
            confidence=float(it.confidence) if it.confidence is not None else None,
            status=it.status,
            source_spans=[
                SourceSpanResponse(
                    page_number=pages_by_id.get(sp.page_id, 1),
                    char_start=sp.char_start,
                    char_end=sp.char_end,
                    bbox=sp.bbox,
                    quoted_text=safe_decrypt_text(sp.quoted_text),
                )
                for sp in it.source_spans
            ],
        )
        for it in items
    ]


@router.get("/{document_id}/status", response_model=DocumentStatusResponse)
def get_document_status(
    document_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DocumentStatusResponse:
    doc = _get_viewable(db, user, document_id)
    return DocumentStatusResponse(
        id=doc.id,
        status=doc.status,
        status_reason=doc.status_reason,
        page_count=doc.page_count,
    )


@router.get("/{document_id}/pages/{page_number}/text")
def get_document_page_text(
    document_id: uuid.UUID,
    page_number: int,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Page text for the source viewer; spans' char offsets index into this text."""
    doc = _get_viewable(db, user, document_id)
    page = db.scalar(
        select(DocumentPage).where(DocumentPage.document_id == doc.id, DocumentPage.page_number == page_number)
    )
    if not page:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Page not found")
    record_audit(
        db,
        action="document.source_view",
        entity_type="discharge_document",
        entity_id=doc.id,
        actor_user_id=user.id,
        ip_address=get_client_ip(request),
        details={"page": page_number},
    )
    db.commit()
    return {
        "page_number": page.page_number,
        "page_count": doc.page_count,
        "text": safe_decrypt_text(page.text),
        "extraction_method": page.extraction_method.value,
        "mean_confidence": float(page.mean_confidence) if page.mean_confidence is not None else None,
        "has_image": bool(page.image_storage_key),
    }


@router.get("/{document_id}/pages/{page_number}/image")
def get_document_page_image(
    document_id: uuid.UUID,
    page_number: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    doc = _get_viewable(db, user, document_id)
    page = db.scalar(
        select(DocumentPage).where(DocumentPage.document_id == doc.id, DocumentPage.page_number == page_number)
    )
    if not page or not page.image_storage_key:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Page image not found")
    img_bytes = get_storage().read_decrypted(page.image_storage_key)
    return Response(content=img_bytes, media_type="image/png", headers={"Cache-Control": "private, no-store"})


@router.post("/{document_id}/reprocess")
def reprocess_document(
    document_id: uuid.UUID,
    request: Request,
    background_tasks: BackgroundTasks,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    doc = _get_viewable(db, user, document_id)
    if doc.status in PROCESSING_STATES:
        raise HTTPException(status_code=409, detail="This document is already being processed.")
    if doc.status == DocumentStatus.PUBLISHED and doc.approved_by is not None:
        raise HTTPException(status_code=409, detail="A doctor already approved this plan; it cannot be reprocessed.")
    doc.status = DocumentStatus.UPLOADED
    doc.status_reason = None
    doc.published_at = None
    enqueue_document_pipeline(db, doc.id)
    record_audit(
        db,
        action="document.reprocess",
        entity_type="discharge_document",
        entity_id=doc.id,
        actor_user_id=user.id,
        ip_address=get_client_ip(request),
    )
    db.commit()
    background_tasks.add_task(run_pipeline_job, doc.id)
    return document_summary(db, doc)


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_document(
    document_id: uuid.UUID,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    doc = db.get(DischargeDocument, document_id)
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    if user.role != UserRole.PATIENT:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only the patient can delete their document")
    assert_can_view_document(db, user, doc)
    doc.deleted_at = datetime.now(timezone.utc)
    record_audit(
        db,
        action="document.delete",
        entity_type="discharge_document",
        entity_id=doc.id,
        actor_user_id=user.id,
        ip_address=get_client_ip(request),
    )
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
