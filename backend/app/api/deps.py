"""Auth + authorization dependencies (SECURITY.md §3)."""

from __future__ import annotations

from collections.abc import Callable

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.errors import api_error
from app.core.security import decode_access_token
from app.db.base import UserRole, VerificationStatus
from app.db.models import (
    DoctorProfile,
    Hospital,
    HospitalMembership,
    PatientProfile,
    User,
)
from app.db.session import get_db

bearer = HTTPBearer(auto_error=False)


def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None:
        raise api_error(401, "unauthenticated", "Please sign in.")
    try:
        payload = decode_access_token(credentials.credentials)
    except Exception as exc:
        raise api_error(401, "unauthenticated", "Your session has expired. Please sign in again.") from exc
    user = db.get(User, payload.get("sub"))
    if user is None or not user.is_active or user.deleted_at is not None:
        raise api_error(401, "unauthenticated", "Account is not available.")
    request.state.user_id = user.id
    return user


def require_roles(*roles: str) -> Callable:
    def dependency(user: User = Depends(get_current_user)) -> User:
        if user.role not in roles:
            raise api_error(403, "forbidden", "You do not have access to this action.")
        return user

    return dependency


def require_verified_email(user: User = Depends(get_current_user)) -> User:
    if user.email_verified_at is None:
        raise api_error(403, "email_unverified", "Please verify your email address first.")
    return user


def get_or_create_patient_profile(db: Session, user: User) -> PatientProfile:
    if user.patient_profile:
        return user.patient_profile
    profile = PatientProfile(user_id=user.id)
    db.add(profile)
    db.flush()
    return profile


def patient_document_or_404(db: Session, user: User, document_id: str):
    """Ownership scoping for patient endpoints (never trust an id alone)."""
    from app.db.models import DischargeDocument

    if user.role != UserRole.PATIENT:
        # Staff access PHI only through membership-scoped review endpoints.
        raise api_error(404, "not_found", "Document not found.")
    profile = get_or_create_patient_profile(db, user)
    doc = db.get(DischargeDocument, document_id)
    if doc is None or doc.patient_id != profile.id or doc.deleted_at is not None:
        raise api_error(404, "not_found", "Document not found.")
    return doc


def display_name(user: User) -> str:
    """First name only — used in UI greeting and as the voice participant name."""
    return (user.full_name or "Patient").split()[0]


# ── Doctor scoping ──────────────────────────────────────────────────────
def doctor_can_review(user: User, db: Session, document) -> bool:
    """Verified doctor + verified hospital + active membership (SECURITY §3)."""
    if user.role != UserRole.DOCTOR or document.hospital_id is None:
        return False
    profile: DoctorProfile | None = user.doctor_profile
    if profile is None or profile.verification_status != VerificationStatus.VERIFIED:
        return False
    hospital = db.get(Hospital, document.hospital_id)
    if hospital is None or hospital.verification_status != VerificationStatus.VERIFIED:
        return False
    membership = (
        db.query(HospitalMembership)
        .filter(
            HospitalMembership.user_id == user.id,
            HospitalMembership.hospital_id == hospital.id,
            HospitalMembership.status == "active",
        )
        .first()
    )
    return membership is not None


def active_memberships(user: User, db: Session) -> list[tuple[HospitalMembership, Hospital]]:
    rows = (
        db.query(HospitalMembership, Hospital)
        .join(Hospital, Hospital.id == HospitalMembership.hospital_id)
        .filter(HospitalMembership.user_id == user.id, HospitalMembership.status == "active")
        .all()
    )
    return [(m, h) for m, h in rows if h.verification_status == VerificationStatus.VERIFIED]


def require_verified_doctor(user: User = Depends(require_roles(UserRole.DOCTOR))) -> User:
    profile = user.doctor_profile
    if profile is None or profile.verification_status != VerificationStatus.VERIFIED:
        raise api_error(403, "doctor_unverified", "Only verified doctors can review documents.")
    return user


__all__ = [
    "get_current_user",
    "require_roles",
    "require_verified_email",
    "get_or_create_patient_profile",
    "patient_document_or_404",
    "display_name",
    "doctor_can_review",
    "active_memberships",
    "require_verified_doctor",
]
