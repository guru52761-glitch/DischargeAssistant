from __future__ import annotations

import uuid

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models.documents import DischargeDocument
from app.db.models.enums import (
    MembershipRole,
    MembershipStatus,
    UserRole,
    VerificationStatus,
)
from app.db.models.identity import PatientProfile, User
from app.db.models.verification import DoctorProfile, Hospital, HospitalMembership


def get_active_verified_hospital_ids(db: Session, user: User) -> list[uuid.UUID]:
    """Return hospital IDs where the user is an active member and the hospital is verified."""
    stmt = (
        select(HospitalMembership.hospital_id)
        .join(Hospital, Hospital.id == HospitalMembership.hospital_id)
        .where(
            HospitalMembership.user_id == user.id,
            HospitalMembership.status == MembershipStatus.ACTIVE,
            Hospital.verification_status == VerificationStatus.VERIFIED,
        )
    )
    return list(db.scalars(stmt).all())


def is_verified_doctor(db: Session, user: User) -> bool:
    """True only if user has role=doctor, verified doctor_profile, and active MFA."""
    if user.role != UserRole.DOCTOR:
        return False
    profile = db.get(DoctorProfile, user.id)
    return bool(profile and profile.verification_status == VerificationStatus.VERIFIED)


def assert_can_view_document(db: Session, user: User, doc: DischargeDocument) -> None:
    """Enforce ownership/membership scoping for viewing a discharge document."""
    if doc.deleted_at is not None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")

    if user.role == UserRole.PATIENT:
        patient = db.scalar(select(PatientProfile).where(PatientProfile.user_id == user.id))
        if patient and doc.patient_id == patient.id:
            return
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    if user.role == UserRole.DOCTOR:
        if not is_verified_doctor(db, user):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Verified clinician status required",
            )
        hospital_ids = get_active_verified_hospital_ids(db, user)
        if doc.hospital_id and doc.hospital_id in hospital_ids:
            return
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")


def assert_can_review_document(db: Session, user: User, doc: DischargeDocument) -> None:
    """Enforce that user is a verified doctor with an active membership in doc's hospital."""
    if doc.deleted_at is not None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    if not is_verified_doctor(db, user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only verified doctors can review documents",
        )
    if not doc.hospital_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Self-uploaded documents have no linked hospital reviewer",
        )
    membership = db.scalar(
        select(HospitalMembership)
        .join(Hospital, Hospital.id == HospitalMembership.hospital_id)
        .where(
            HospitalMembership.hospital_id == doc.hospital_id,
            HospitalMembership.user_id == user.id,
            HospitalMembership.membership_role == MembershipRole.DOCTOR,
            HospitalMembership.status == MembershipStatus.ACTIVE,
            Hospital.verification_status == VerificationStatus.VERIFIED,
        )
    )
    if not membership:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Active verified membership in the document's hospital is required",
        )


def assert_verified_hospital_admin(db: Session, user: User, hospital_id: uuid.UUID) -> Hospital:
    """Ensure user is an active hospital_admin for the given hospital."""
    hospital = db.get(Hospital, hospital_id)
    if not hospital:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Hospital not found")
    membership = db.scalar(
        select(HospitalMembership).where(
            HospitalMembership.hospital_id == hospital_id,
            HospitalMembership.user_id == user.id,
            HospitalMembership.membership_role == MembershipRole.HOSPITAL_ADMIN,
            HospitalMembership.status == MembershipStatus.ACTIVE,
        )
    )
    if not membership:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Hospital admin access denied")
    return hospital
