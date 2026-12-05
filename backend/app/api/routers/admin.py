"""Platform-admin verification queue and decisions."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import require_roles
from app.core.errors import api_error
from app.db.base import UserRole, VerificationStatus
from app.db.models import (
    DoctorProfile,
    Hospital,
    HospitalMembership,
    User,
    VerificationRequest,
)
from app.db.session import get_db
from app.schemas import VerificationDecisionRequest, VerificationQueueItem
from app.services.audit import audit

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/stats")
def stats(user: User = Depends(require_roles(UserRole.PLATFORM_ADMIN)), db: Session = Depends(get_db)):
    return {
        "users": db.query(User).count(),
        "hospitals": db.query(Hospital).count(),
        "verified_hospitals": db.query(Hospital)
        .filter(Hospital.verification_status == VerificationStatus.VERIFIED)
        .count(),
        "doctors": db.query(DoctorProfile).count(),
        "verified_doctors": db.query(DoctorProfile)
        .filter(DoctorProfile.verification_status == VerificationStatus.VERIFIED)
        .count(),
        "pending_verifications": db.query(VerificationRequest)
        .filter(
            VerificationRequest.status.in_(
                [VerificationStatus.PENDING, VerificationStatus.UNDER_REVIEW]
            )
        )
        .count(),
    }


@router.get("/verifications", response_model=list[VerificationQueueItem])
def verification_queue(
    user: User = Depends(require_roles(UserRole.PLATFORM_ADMIN)), db: Session = Depends(get_db)
):
    rows = (
        db.query(VerificationRequest)
        .filter(
            VerificationRequest.status.in_(
                [
                    VerificationStatus.PENDING,
                    VerificationStatus.UNDER_REVIEW,
                    VerificationStatus.VERIFIED,
                    VerificationStatus.REJECTED,
                ]
            )
        )
        .order_by(VerificationRequest.submitted_at.desc())
        .limit(200)
        .all()
    )
    result: list[VerificationQueueItem] = []
    for row in rows:
        if row.subject_type == "hospital":
            hospital = db.get(Hospital, row.subject_id)
            if hospital is None:
                continue
            result.append(
                VerificationQueueItem(
                    id=row.id,
                    subject_type="hospital",
                    subject_id=hospital.id,
                    subject_name=hospital.name,
                    status=row.status,
                    submitted_at=row.submitted_at.isoformat() if row.submitted_at else None,
                    details={
                        "registration_number": hospital.registration_number,
                        "authority": hospital.registration_authority,
                        "city": hospital.city,
                        "contact_email": hospital.contact_email,
                        "hospital_status": hospital.verification_status,
                    },
                )
            )
        else:
            doctor_user = db.get(User, row.subject_id)
            if doctor_user is None:
                continue
            profile = doctor_user.doctor_profile
            result.append(
                VerificationQueueItem(
                    id=row.id,
                    subject_type="doctor",
                    subject_id=doctor_user.id,
                    subject_name=doctor_user.full_name,
                    status=row.status,
                    submitted_at=row.submitted_at.isoformat() if row.submitted_at else None,
                    details={
                        "email": doctor_user.email,
                        "registration_number": profile.medical_registration_number if profile else None,
                        "council": profile.registration_council if profile else None,
                        "doctor_status": profile.verification_status if profile else "pending",
                    },
                )
            )
    return result


@router.post("/verifications/{request_id}/decision")
def decide(
    request_id: str,
    payload: VerificationDecisionRequest,
    admin: User = Depends(require_roles(UserRole.PLATFORM_ADMIN)),
    db: Session = Depends(get_db),
):
    row = db.get(VerificationRequest, request_id)
    if row is None:
        raise api_error(404, "not_found", "Verification request not found.")
    if payload.decision not in {VerificationStatus.VERIFIED, VerificationStatus.REJECTED}:
        raise api_error(422, "invalid_decision", "Decision must be verified or rejected.")
    if payload.decision == VerificationStatus.REJECTED and not payload.reason:
        raise api_error(422, "reason_required", "Provide a reason when rejecting.")

    row.status = payload.decision
    row.reviewer_id = admin.id
    row.decision_reason = payload.reason
    row.decided_at = datetime.now(UTC)

    if row.subject_type == "hospital":
        hospital = db.get(Hospital, row.subject_id)
        if hospital is None:
            raise api_error(404, "not_found", "Hospital not found.")
        hospital.verification_status = payload.decision
        if payload.decision == VerificationStatus.VERIFIED:
            hospital.verified_at = datetime.now(UTC)
            hospital.verified_by = admin.id
            for membership in db.query(HospitalMembership).filter(
                HospitalMembership.hospital_id == hospital.id,
                HospitalMembership.membership_role == "hospital_admin",
            ):
                membership.status = "active"
        else:
            for membership in db.query(HospitalMembership).filter(
                HospitalMembership.hospital_id == hospital.id
            ):
                membership.status = "revoked"
    else:
        doctor_user = db.get(User, row.subject_id)
        profile = doctor_user.doctor_profile if doctor_user else None
        if profile is None:
            raise api_error(404, "not_found", "Doctor profile not found.")
        profile.verification_status = payload.decision
        if payload.decision == VerificationStatus.VERIFIED:
            profile.verified_at = datetime.now(UTC)
            profile.verified_by = admin.id
            for membership in db.query(HospitalMembership).filter(
                HospitalMembership.user_id == doctor_user.id,
                HospitalMembership.attested_at.isnot(None),
            ):
                membership.status = "active"
        else:
            for membership in db.query(HospitalMembership).filter(
                HospitalMembership.user_id == doctor_user.id
            ):
                membership.status = "revoked"

    audit(
        db,
        action=f"verification.{payload.decision}",
        actor_user_id=admin.id,
        entity_type=row.subject_type,
        entity_id=row.subject_id,
        details={"request_id": row.id},
    )
    return {"ok": True, "status": row.status}


@router.post("/hospitals/{hospital_id}/suspend")
def suspend_hospital(
    hospital_id: str,
    admin: User = Depends(require_roles(UserRole.PLATFORM_ADMIN)),
    db: Session = Depends(get_db),
):
    hospital = db.get(Hospital, hospital_id)
    if hospital is None:
        raise api_error(404, "not_found", "Hospital not found.")
    hospital.verification_status = VerificationStatus.SUSPENDED
    for membership in db.query(HospitalMembership).filter(HospitalMembership.hospital_id == hospital.id):
        membership.status = "revoked"
    audit(db, action="hospital.suspend", actor_user_id=admin.id, entity_type="hospital", entity_id=hospital.id)
    return {"ok": True}
