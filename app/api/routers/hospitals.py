from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_client_ip, get_current_user, require_role
from app.core.encryption import get_encryptor, safe_decrypt_text
from app.core.permissions import assert_verified_hospital_admin
from app.db.models.enums import (
    MembershipRole,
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
from app.schemas.verification import (
    DoctorInviteRequest,
    HospitalCreateRequest,
    HospitalResponse,
    VerificationRequestResponse,
)
from app.services.audit import record_audit
from app.services.mailer import get_mailer
from app.services.storage import get_storage

router = APIRouter(prefix="/hospitals", tags=["hospitals"])


@router.post("", response_model=HospitalResponse, status_code=status.HTTP_201_CREATED)
def create_hospital(
    body: HospitalCreateRequest,
    request: Request,
    user: User = Depends(require_role(UserRole.HOSPITAL_ADMIN)),
    db: Session = Depends(get_db),
) -> HospitalResponse:
    dup = db.scalar(
        select(Hospital).where(
            Hospital.registration_authority == body.registration_authority,
            Hospital.registration_number == body.registration_number,
        )
    )
    if dup:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Hospital with this registration authority and number already exists",
        )

    hospital = Hospital(
        name=body.name,
        registration_number=body.registration_number,
        registration_authority=body.registration_authority,
        address_line=body.address_line,
        city=body.city,
        state=body.state,
        postal_code=body.postal_code,
        country=body.country,
        contact_email=body.contact_email.lower(),
        contact_phone=body.contact_phone,
        requires_doctor_signoff=body.requires_doctor_signoff,
        verification_status=VerificationStatus.PENDING,
    )
    db.add(hospital)
    db.flush()

    db.add(
        HospitalMembership(
            hospital_id=hospital.id,
            user_id=user.id,
            membership_role=MembershipRole.HOSPITAL_ADMIN,
            status=MembershipStatus.ACTIVE,
            invited_by=user.id,
        )
    )
    record_audit(
        db,
        action="hospital.create",
        entity_type="hospital",
        entity_id=hospital.id,
        actor_user_id=user.id,
        ip_address=get_client_ip(request),
    )
    db.commit()
    db.refresh(hospital)
    return HospitalResponse(
        id=hospital.id,
        name=hospital.name,
        registration_number=hospital.registration_number,
        registration_authority=hospital.registration_authority,
        city=hospital.city,
        state=hospital.state,
        verification_status=hospital.verification_status,
        requires_doctor_signoff=hospital.requires_doctor_signoff,
        verified_at=hospital.verified_at,
    )


@router.get("/mine")
def my_hospitals(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    """Hospitals the current user belongs to (any membership status)."""
    rows = db.execute(
        select(Hospital, HospitalMembership)
        .join(HospitalMembership, HospitalMembership.hospital_id == Hospital.id)
        .where(HospitalMembership.user_id == user.id)
        .order_by(Hospital.created_at.asc())
    ).all()
    out = []
    for hospital, membership in rows:
        latest = db.scalar(
            select(VerificationRequest)
            .where(
                VerificationRequest.subject_type == VerificationSubject.HOSPITAL,
                VerificationRequest.subject_id == hospital.id,
            )
            .order_by(VerificationRequest.submitted_at.desc())
        )
        out.append(
            {
                **_hospital_dict(hospital),
                "membership_role": membership.membership_role.value,
                "membership_status": membership.status.value,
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
            }
        )
    return out


@router.get("/{hospital_id}/members")
def hospital_members(
    hospital_id: uuid.UUID,
    user: User = Depends(require_role(UserRole.HOSPITAL_ADMIN)),
    db: Session = Depends(get_db),
) -> list[dict]:
    assert_verified_hospital_admin(db, user, hospital_id)
    rows = db.execute(
        select(HospitalMembership, User)
        .join(User, User.id == HospitalMembership.user_id)
        .where(HospitalMembership.hospital_id == hospital_id)
        .order_by(HospitalMembership.created_at.asc())
    ).all()
    out = []
    for membership, member in rows:
        profile = db.get(DoctorProfile, member.id) if member.role == UserRole.DOCTOR else None
        out.append(
            {
                "user_id": str(member.id),
                "email": member.email,
                "full_name": safe_decrypt_text(member.full_name),
                "membership_role": membership.membership_role.value,
                "membership_status": membership.status.value,
                "doctor_verification_status": profile.verification_status.value if profile else None,
                "specialization": profile.specialization if profile else None,
            }
        )
    return out


@router.get("/{hospital_id}", response_model=HospitalResponse)
def get_hospital(
    hospital_id: uuid.UUID,
    user: User = Depends(require_role(UserRole.HOSPITAL_ADMIN, UserRole.PLATFORM_ADMIN, UserRole.DOCTOR)),
    db: Session = Depends(get_db),
) -> HospitalResponse:
    hospital = db.get(Hospital, hospital_id)
    if not hospital:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Hospital not found")
    return HospitalResponse(
        id=hospital.id,
        name=hospital.name,
        registration_number=hospital.registration_number,
        registration_authority=hospital.registration_authority,
        city=hospital.city,
        state=hospital.state,
        verification_status=hospital.verification_status,
        requires_doctor_signoff=hospital.requires_doctor_signoff,
        verified_at=hospital.verified_at,
    )


@router.post("/{hospital_id}/verification", response_model=VerificationRequestResponse)
async def submit_hospital_verification(
    hospital_id: uuid.UUID,
    request: Request,
    document_kind: str = Form("hospital_registration_certificate"),
    file: UploadFile = File(...),
    user: User = Depends(require_role(UserRole.HOSPITAL_ADMIN)),
    db: Session = Depends(get_db),
) -> VerificationRequestResponse:
    hospital = assert_verified_hospital_admin(db, user, hospital_id)
    data = await file.read()
    storage_key, sha256 = get_storage().save_encrypted(data, prefix="verification")
    enc_key = get_encryptor().encrypt_text(storage_key) or storage_key

    vr = VerificationRequest(
        subject_type=VerificationSubject.HOSPITAL,
        subject_id=hospital.id,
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
        action="hospital.verification_submitted",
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


@router.post("/{hospital_id}/invitations")
def invite_doctor(
    hospital_id: uuid.UUID,
    body: DoctorInviteRequest,
    request: Request,
    user: User = Depends(require_role(UserRole.HOSPITAL_ADMIN)),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    hospital = assert_verified_hospital_admin(db, user, hospital_id)
    if hospital.verification_status != VerificationStatus.VERIFIED:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your hospital must be verified by a platform admin before you can invite doctors.",
        )

    doctor_user = db.scalar(select(User).where(User.email == body.email.lower()))
    if not doctor_user or doctor_user.role != UserRole.DOCTOR:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No doctor account uses this email. Ask the doctor to register as a Doctor first.",
        )

    existing = db.scalar(
        select(HospitalMembership).where(
            HospitalMembership.hospital_id == hospital.id,
            HospitalMembership.user_id == doctor_user.id,
        )
    )
    if existing:
        existing.status = MembershipStatus.INVITED
    else:
        db.add(
            HospitalMembership(
                hospital_id=hospital.id,
                user_id=doctor_user.id,
                membership_role=MembershipRole.DOCTOR,
                status=MembershipStatus.INVITED,
                invited_by=user.id,
            )
        )

    get_mailer().send_doctor_invitation(doctor_user.email, hospital.name)
    record_audit(
        db,
        action="doctor.invited",
        entity_type="hospital",
        entity_id=hospital.id,
        actor_user_id=user.id,
        ip_address=get_client_ip(request),
        details={"doctor_user_id": str(doctor_user.id)},
    )
    db.commit()
    return {"status": "invited"}


@router.post("/{hospital_id}/doctors/{uid}/attest")
def attest_doctor_affiliation(
    hospital_id: uuid.UUID,
    uid: uuid.UUID,
    request: Request,
    user: User = Depends(require_role(UserRole.HOSPITAL_ADMIN)),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    hospital = assert_verified_hospital_admin(db, user, hospital_id)
    if hospital.verification_status != VerificationStatus.VERIFIED:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Hospital not verified")

    membership = db.scalar(
        select(HospitalMembership).where(
            HospitalMembership.hospital_id == hospital.id,
            HospitalMembership.user_id == uid,
            HospitalMembership.membership_role == MembershipRole.DOCTOR,
        )
    )
    if not membership:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Doctor membership not found")

    membership.status = MembershipStatus.ACTIVE
    record_audit(
        db,
        action="doctor.affiliation_attested",
        entity_type="hospital_membership",
        entity_id=membership.id,
        actor_user_id=user.id,
        ip_address=get_client_ip(request),
        details={"hospital_id": str(hospital.id), "doctor_user_id": str(uid)},
    )
    db.commit()
    return {"status": "active"}


def _hospital_dict(h: Hospital) -> dict:
    return {
        "id": str(h.id),
        "name": h.name,
        "registration_number": h.registration_number,
        "registration_authority": h.registration_authority,
        "city": h.city,
        "state": h.state,
        "contact_email": h.contact_email,
        "verification_status": h.verification_status.value,
        "requires_doctor_signoff": h.requires_doctor_signoff,
        "verified_at": h.verified_at.isoformat() if h.verified_at else None,
    }
