from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_client_ip, require_role, staff_mfa_required
from app.core.encryption import get_encryptor
from app.db.models.enums import UserRole, VerificationStatus, VerificationSubject
from app.db.models.identity import User
from app.db.models.verification import (
    DoctorProfile,
    Hospital,
    HospitalMembership,
    VerificationDocument,
    VerificationRequest,
)
from app.db.session import get_db
from app.schemas.verification import VerificationRequestResponse
from app.services.audit import record_audit
from app.services.storage import get_storage

router = APIRouter(prefix="/doctors", tags=["doctors"])


@router.get("/me")
def doctor_me(
    user: User = Depends(require_role(UserRole.DOCTOR)),
    db: Session = Depends(get_db),
) -> dict:
    """Doctor's verification status and hospital memberships."""
    profile = db.get(DoctorProfile, user.id)
    latest = db.scalar(
        select(VerificationRequest)
        .where(VerificationRequest.subject_type == VerificationSubject.DOCTOR, VerificationRequest.subject_id == user.id)
        .order_by(VerificationRequest.submitted_at.desc())
    )
    rows = db.execute(
        select(HospitalMembership, Hospital)
        .join(Hospital, Hospital.id == HospitalMembership.hospital_id)
        .where(HospitalMembership.user_id == user.id)
    ).all()
    return {
        "profile": (
            {
                "medical_registration_number": profile.medical_registration_number,
                "registration_council": profile.registration_council,
                "registration_year": profile.registration_year,
                "specialization": profile.specialization,
                "verification_status": profile.verification_status.value,
                "verified_at": profile.verified_at.isoformat() if profile.verified_at else None,
            }
            if profile
            else None
        ),
        "latest_verification": (
            {
                "id": str(latest.id),
                "status": latest.status.value,
                "decision_reason": latest.decision_reason,
                "submitted_at": latest.submitted_at.isoformat(),
            }
            if latest
            else None
        ),
        "memberships": [
            {
                "hospital_id": str(h.id),
                "hospital_name": h.name,
                "hospital_verification_status": h.verification_status.value,
                "membership_status": m.status.value,
                "membership_role": m.membership_role.value,
            }
            for m, h in rows
        ],
        "can_review": bool(
            profile
            and profile.verification_status == VerificationStatus.VERIFIED
            and any(
                m.status.value == "active" and h.verification_status == VerificationStatus.VERIFIED for m, h in rows
            )
        ),
    }


@router.post("/me/verification", response_model=VerificationRequestResponse)
async def submit_doctor_verification(
    request: Request,
    medical_registration_number: str = Form(...),
    registration_council: str = Form(...),
    registration_year: int | None = Form(None),
    specialization: str | None = Form(None),
    document_kind: str = Form("medical_registration_certificate"),
    file: UploadFile = File(...),
    user: User = Depends(require_role(UserRole.DOCTOR)),
    db: Session = Depends(get_db),
) -> VerificationRequestResponse:
    if staff_mfa_required(user) and not user.mfa_secret:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Enable two-factor authentication (Settings → Security) before submitting verification.",
        )
    if not medical_registration_number.strip() or not registration_council.strip():
        raise HTTPException(status_code=400, detail="Registration number and council are required.")

    dup = db.scalar(
        select(DoctorProfile).where(
            DoctorProfile.registration_council == registration_council,
            DoctorProfile.medical_registration_number == medical_registration_number,
            DoctorProfile.user_id != user.id,
        )
    )
    if dup:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Medical registration number already registered",
        )

    profile = db.get(DoctorProfile, user.id)
    if profile:
        profile.medical_registration_number = medical_registration_number
        profile.registration_council = registration_council
        profile.registration_year = registration_year
        profile.specialization = specialization
        profile.verification_status = VerificationStatus.PENDING
    else:
        profile = DoctorProfile(
            user_id=user.id,
            medical_registration_number=medical_registration_number,
            registration_council=registration_council,
            registration_year=registration_year,
            specialization=specialization,
            verification_status=VerificationStatus.PENDING,
        )
        db.add(profile)

    data = await file.read()
    storage_key, sha256 = get_storage().save_encrypted(data, prefix="verification")
    enc_key = get_encryptor().encrypt_text(storage_key) or storage_key

    vr = VerificationRequest(
        subject_type=VerificationSubject.DOCTOR,
        subject_id=user.id,
        submitted_by=user.id,
        status=VerificationStatus.PENDING,
    )
    db.add(vr)
    db.flush()

    db.add(
        VerificationDocument(
            verification_request_id=vr.id,
            document_kind=document_kind,
            storage_key=enc_key,
            sha256=sha256,
            mime_type=file.content_type or "application/pdf",
        )
    )
    record_audit(
        db,
        action="doctor.verification_submitted",
        entity_type="verification_request",
        entity_id=vr.id,
        actor_user_id=user.id,
        ip_address=get_client_ip(request),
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
