from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_client_ip, require_role
from app.core.encryption import safe_decrypt_text
from app.db.models.documents import DischargeDocument
from app.db.models.enums import (
    MembershipStatus,
    UserRole,
    VerificationStatus,
    VerificationSubject,
)
from app.db.models.identity import User
from app.db.models.verification import (
    DoctorProfile,
    Hospital,
    HospitalMembership,
    VerificationDocument,
    VerificationRequest,
)
from app.db.session import get_db
from app.schemas.verification import VerificationDecisionRequest, VerificationRequestResponse
from app.services.audit import record_audit
from app.services.storage import get_storage

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/verifications")
def list_verifications(
    status_filter: VerificationStatus | None = None,
    _admin: User = Depends(require_role(UserRole.PLATFORM_ADMIN)),
    db: Session = Depends(get_db),
) -> list[dict]:
    stmt = select(VerificationRequest).order_by(VerificationRequest.submitted_at.desc())
    if status_filter is not None:
        stmt = stmt.where(VerificationRequest.status == status_filter)
    out = []
    for r in db.scalars(stmt).all():
        submitter = db.get(User, r.submitted_by)
        subject: dict = {}
        if r.subject_type == VerificationSubject.HOSPITAL:
            h = db.get(Hospital, r.subject_id)
            if h:
                subject = {
                    "name": h.name,
                    "registration_number": h.registration_number,
                    "registration_authority": h.registration_authority,
                    "city": h.city,
                    "state": h.state,
                    "contact_email": h.contact_email,
                    "current_status": h.verification_status.value,
                }
        else:
            p = db.get(DoctorProfile, r.subject_id)
            u = db.get(User, r.subject_id)
            subject = {
                "name": safe_decrypt_text(u.full_name) if u else None,
                "email": u.email if u else None,
                "registration_number": p.medical_registration_number if p else None,
                "registration_authority": p.registration_council if p else None,
                "registration_year": p.registration_year if p else None,
                "specialization": p.specialization if p else None,
                "current_status": p.verification_status.value if p else None,
            }
        out.append(
            {
                "id": str(r.id),
                "subject_type": r.subject_type.value,
                "subject_id": str(r.subject_id),
                "status": r.status.value,
                "decision_reason": r.decision_reason,
                "submitted_at": r.submitted_at.isoformat(),
                "decided_at": r.decided_at.isoformat() if r.decided_at else None,
                "submitted_by_email": submitter.email if submitter else None,
                "subject": subject,
                "documents": [
                    {"id": str(d.id), "document_kind": d.document_kind, "mime_type": d.mime_type}
                    for d in r.documents
                ],
            }
        )
    return out


@router.get("/verifications/{verification_id}/documents/{document_id}")
def download_verification_document(
    verification_id: uuid.UUID,
    document_id: uuid.UUID,
    request: Request,
    admin: User = Depends(require_role(UserRole.PLATFORM_ADMIN)),
    db: Session = Depends(get_db),
) -> Response:
    vdoc = db.get(VerificationDocument, document_id)
    if not vdoc or vdoc.verification_request_id != verification_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Verification document not found")
    storage_key = safe_decrypt_text(vdoc.storage_key) or vdoc.storage_key
    data = get_storage().read_decrypted(storage_key)
    record_audit(
        db,
        action="verification.document_view",
        entity_type="verification_request",
        entity_id=verification_id,
        actor_user_id=admin.id,
        ip_address=get_client_ip(request),
    )
    db.commit()
    return Response(
        content=data,
        media_type=vdoc.mime_type or "application/octet-stream",
        headers={"Cache-Control": "private, no-store", "Content-Disposition": "inline"},
    )


@router.get("/stats")
def platform_stats(
    _admin: User = Depends(require_role(UserRole.PLATFORM_ADMIN)),
    db: Session = Depends(get_db),
) -> dict:
    """Aggregate counts only — no PHI."""
    users_by_role = dict(db.execute(select(User.role, func.count()).group_by(User.role)).all())
    docs_by_status = dict(db.execute(select(DischargeDocument.status, func.count()).group_by(DischargeDocument.status)).all())
    hospitals_by_status = dict(db.execute(select(Hospital.verification_status, func.count()).group_by(Hospital.verification_status)).all())
    pending = db.scalar(
        select(func.count()).select_from(VerificationRequest).where(VerificationRequest.status == VerificationStatus.PENDING)
    )
    return {
        "users_by_role": {k.value: v for k, v in users_by_role.items()},
        "documents_by_status": {k.value: v for k, v in docs_by_status.items()},
        "hospitals_by_status": {k.value: v for k, v in hospitals_by_status.items()},
        "pending_verifications": pending or 0,
    }


@router.post("/verifications/{verification_id}/decision", response_model=VerificationRequestResponse)
def decide_verification(
    verification_id: uuid.UUID,
    body: VerificationDecisionRequest,
    request: Request,
    admin: User = Depends(require_role(UserRole.PLATFORM_ADMIN)),
    db: Session = Depends(get_db),
) -> VerificationRequestResponse:
    vr = db.get(VerificationRequest, verification_id)
    if not vr:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Verification request not found")

    if body.status in {VerificationStatus.REJECTED, VerificationStatus.SUSPENDED} and not body.decision_reason:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="decision_reason is required when rejecting or suspending",
        )

    now = datetime.now(timezone.utc)
    vr.status = body.status
    vr.reviewer_id = admin.id
    vr.decision_reason = body.decision_reason
    vr.decided_at = now

    if vr.subject_type == VerificationSubject.HOSPITAL:
        hospital = db.get(Hospital, vr.subject_id)
        if not hospital:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Hospital not found")
        hospital.verification_status = body.status
        if body.status == VerificationStatus.VERIFIED:
            hospital.verified_at = now
            hospital.verified_by = admin.id
        elif body.status == VerificationStatus.SUSPENDED:
            # Immediately revoke active memberships on hospital suspension
            memberships = db.scalars(
                select(HospitalMembership).where(HospitalMembership.hospital_id == hospital.id)
            ).all()
            for m in memberships:
                m.status = MembershipStatus.REVOKED

    elif vr.subject_type == VerificationSubject.DOCTOR:
        doc_profile = db.get(DoctorProfile, vr.subject_id)
        if not doc_profile:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Doctor profile not found")
        doc_profile.verification_status = body.status
        if body.status == VerificationStatus.VERIFIED:
            doc_profile.verified_at = now
            doc_profile.verified_by = admin.id

    record_audit(
        db,
        action="verification.decision",
        entity_type="verification_request",
        entity_id=vr.id,
        actor_user_id=admin.id,
        ip_address=get_client_ip(request),
        details={
            "subject_type": vr.subject_type.value,
            "subject_id": str(vr.subject_id),
            "decision": body.status.value,
        },
    )
    db.commit()
    db.refresh(vr)
    return VerificationRequestResponse(
        id=vr.id,
        subject_type=vr.subject_type,
        subject_id=vr.subject_id,
        status=vr.status,
        decision_reason=vr.decision_reason,
        submitted_at=vr.submitted_at,
        decided_at=vr.decided_at,
    )
