"""Hospital-admin views: documents uploaded for their hospital and bulk upload."""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, UploadFile
from sqlalchemy.orm import Session

from app.api.deps import active_memberships, require_roles
from app.core.config import settings
from app.core.errors import api_error
from app.db.base import DocumentStatus, UserRole, VerificationStatus
from app.db.models import (
    DischargeDocument,
    Hospital,
    HospitalMembership,
    PatientProfile,
    ReviewFlag,
    User,
)
from app.db.session import get_db
from app.services.audit import audit
from app.services.storage import sha256_hex, store_document_file

router = APIRouter(tags=["hospital"])


@router.get("/hospital/documents")
def hospital_documents(user: User = Depends(require_roles(UserRole.HOSPITAL_ADMIN, UserRole.DOCTOR)), db: Session = Depends(get_db)):
    memberships = active_memberships(user, db)
    hospital_ids = [h.id for _, h in memberships]
    if not hospital_ids:
        return {"documents": []}
    docs = (
        db.query(DischargeDocument)
        .filter(
            DischargeDocument.hospital_id.in_(hospital_ids),
            DischargeDocument.deleted_at.is_(None),
        )
        .order_by(DischargeDocument.created_at.desc())
        .limit(200)
        .all()
    )
    hospitals = {h.id: h for _, h in memberships}
    patients = {
        p.id: p
        for p in db.query(PatientProfile).filter(PatientProfile.id.in_([d.patient_id for d in docs] or [""]))
    }
    result = []
    for doc in docs:
        open_flags = (
            db.query(ReviewFlag)
            .filter(ReviewFlag.document_id == doc.id, ReviewFlag.status == "open")
            .count()
        )
        patient = patients.get(doc.patient_id)
        patient_name = patient.user.full_name if patient and patient.user else "Patient"
        result.append(
            {
                "id": doc.id,
                "filename": doc.original_filename,
                "status": doc.status,
                "created_at": doc.created_at.isoformat() if doc.created_at else None,
                "hospital": hospitals[doc.hospital_id].name if doc.hospital_id in hospitals else None,
                "patient_name": patient_name,
                "open_flags": open_flags,
            }
        )
    return {"documents": result}


@router.post("/hospital/documents", status_code=201)
async def hospital_upload(
    file: UploadFile = File(...),
    hospital_id: str = Form(...),
    patient_name: str = Form(default="Patient"),
    user: User = Depends(require_roles(UserRole.HOSPITAL_ADMIN, UserRole.DOCTOR)),
    db: Session = Depends(get_db),
):
    """Hospital staff upload a discharge document on behalf of a patient."""
    membership = (
        db.query(HospitalMembership)
        .filter(
            HospitalMembership.hospital_id == hospital_id,
            HospitalMembership.user_id == user.id,
            HospitalMembership.status == "active",
        )
        .first()
    )
    hospital = db.get(Hospital, hospital_id)
    if membership is None or hospital is None or hospital.verification_status != VerificationStatus.VERIFIED:
        raise api_error(403, "forbidden", "Only active members of a verified hospital can upload here.")
    if user.role == UserRole.DOCTOR:
        profile = user.doctor_profile
        if profile is None or profile.verification_status != VerificationStatus.VERIFIED:
            raise api_error(403, "doctor_unverified", "Verify your medical registration first.")

    data = await file.read()
    if not data or len(data) > settings.max_upload_mb * 1024 * 1024:
        raise api_error(422, "invalid_file", f"Provide a file under {settings.max_upload_mb} MB.")
    mime = (file.content_type or "").lower()
    if mime not in {"application/pdf", "image/jpeg", "image/png"}:
        raise api_error(415, "unsupported_type", "Upload a PDF, JPEG, or PNG file.")

    # Hospital-onboarded patients are represented by a profile without a user
    # login until they claim it with a one-time code (SECURITY.md §2).
    patient = PatientProfile(user_id=None)
    db.add(patient)
    db.flush()
    doc = DischargeDocument(
        patient_id=patient.id,
        hospital_id=hospital.id,
        uploaded_by=user.id,
        original_filename=(file.filename or "discharge.pdf")[:280],
        storage_key="pending",
        mime_type=mime,
        sha256=sha256_hex(data),
        status=DocumentStatus.UPLOADED,
    )
    db.add(doc)
    db.flush()
    doc.storage_key = store_document_file(data, doc.id, doc.original_filename)
    audit(
        db,
        action="document.upload_for_patient",
        actor_user_id=user.id,
        entity_type="discharge_document",
        entity_id=doc.id,
        details={"hospital_id": hospital.id},
    )
    db.commit()

    from app.api.routers.documents import _start_processing

    _start_processing(doc.id)
    return {"id": doc.id, "status": doc.status, "patient_name": patient_name}
