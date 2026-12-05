"""Hospital registration, membership and doctor-related endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import active_memberships, get_current_user, require_roles
from app.core.errors import api_error
from app.db.base import UserRole, VerificationStatus, now
from app.db.models import (
    DoctorProfile,
    Hospital,
    HospitalMembership,
    User,
    VerificationRequest,
)
from app.db.session import get_db
from app.schemas import (
    DoctorVerificationSubmit,
    HospitalOut,
    HospitalRegisterRequest,
)
from app.services.audit import audit

router = APIRouter(tags=["hospitals"])


def _hospital_out(h: Hospital) -> HospitalOut:
    return HospitalOut(
        id=h.id,
        name=h.name,
        city=h.city,
        verification_status=h.verification_status,
        requires_doctor_signoff=h.requires_doctor_signoff,
        registration_number=h.registration_number,
        registration_authority=h.registration_authority,
    )


@router.post("/hospitals", response_model=HospitalOut, status_code=201)
def register_hospital(
    payload: HospitalRegisterRequest,
    user: User = Depends(require_roles(UserRole.HOSPITAL_ADMIN)),
    db: Session = Depends(get_db),
):
    existing = (
        db.query(Hospital).filter(Hospital.registration_number == payload.registration_number).first()
    )
    if existing is not None:
        membership = (
            db.query(HospitalMembership)
            .filter(
                HospitalMembership.hospital_id == existing.id,
                HospitalMembership.user_id == user.id,
            )
            .first()
        )
        if membership is None:
            raise api_error(409, "duplicate_registration", "A hospital with this registration already exists.")
        return _hospital_out(existing)
    hospital = Hospital(
        name=payload.name,
        registration_number=payload.registration_number,
        registration_authority=payload.registration_authority,
        address_line=payload.address_line,
        city=payload.city,
        state=payload.state,
        postal_code=payload.postal_code,
        contact_email=str(payload.contact_email),
        contact_phone=payload.contact_phone,
    )
    db.add(hospital)
    db.flush()
    db.add(
        HospitalMembership(
            hospital_id=hospital.id,
            user_id=user.id,
            membership_role="hospital_admin",
            status="invited",
        )
    )
    db.add(
        VerificationRequest(
            subject_type="hospital",
            subject_id=hospital.id,
            submitted_by=user.id,
            status=VerificationStatus.PENDING,
        )
    )
    audit(db, action="hospital.register", actor_user_id=user.id, entity_type="hospital", entity_id=hospital.id)
    return _hospital_out(hospital)


@router.get("/hospitals/mine")
def my_hospitals(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    memberships = active_memberships(user, db)
    return {
        "hospitals": [
            {
                **_hospital_out(h).model_dump(),
                "membership_role": m.membership_role,
                "requires_doctor_signoff": h.requires_doctor_signoff,
            }
            for m, h in memberships
        ]
    }


@router.post("/hospitals/{hospital_id}/verification")
def submit_verification(
    hospital_id: str,
    user: User = Depends(require_roles(UserRole.HOSPITAL_ADMIN)),
    db: Session = Depends(get_db),
):
    hospital = db.get(Hospital, hospital_id)
    if hospital is None:
        raise api_error(404, "not_found", "Hospital not found.")
    membership = (
        db.query(HospitalMembership)
        .filter(
            HospitalMembership.hospital_id == hospital.id,
            HospitalMembership.user_id == user.id,
            HospitalMembership.membership_role == "hospital_admin",
        )
        .first()
    )
    if membership is None:
        raise api_error(403, "forbidden", "You are not an admin of this hospital.")
    pending = (
        db.query(VerificationRequest)
        .filter(
            VerificationRequest.subject_type == "hospital",
            VerificationRequest.subject_id == hospital.id,
            VerificationRequest.status.in_([VerificationStatus.PENDING, VerificationStatus.UNDER_REVIEW]),
        )
        .first()
    )
    if pending is None:
        db.add(
            VerificationRequest(
                subject_type="hospital",
                subject_id=hospital.id,
                submitted_by=user.id,
                status=VerificationStatus.PENDING,
            )
        )
    audit(db, action="hospital.verification_submitted", actor_user_id=user.id, entity_type="hospital", entity_id=hospital.id)
    return {"ok": True, "status": hospital.verification_status}


@router.get("/hospitals/{hospital_id}/doctors")
def list_doctors(
    hospital_id: str,
    user: User = Depends(require_roles(UserRole.HOSPITAL_ADMIN)),
    db: Session = Depends(get_db),
):
    membership = (
        db.query(HospitalMembership)
        .filter(
            HospitalMembership.hospital_id == hospital_id,
            HospitalMembership.user_id == user.id,
            HospitalMembership.status == "active",
        )
        .first()
    )
    if membership is None:
        raise api_error(403, "forbidden", "Not your hospital.")
    rows = (
        db.query(HospitalMembership, User, DoctorProfile)
        .join(User, User.id == HospitalMembership.user_id)
        .outerjoin(DoctorProfile, DoctorProfile.user_id == User.id)
        .filter(HospitalMembership.hospital_id == hospital_id)
        .all()
    )
    return {
        "doctors": [
            {
                "user_id": u.id,
                "name": u.full_name,
                "email": u.email,
                "membership_status": m.status,
                "doctor_status": profile.verification_status if profile else None,
                "registration_number": profile.medical_registration_number if profile else None,
                "council": profile.registration_council if profile else None,
                "attested_at": m.attested_at.isoformat() if m.attested_at else None,
            }
            for m, u, profile in rows
        ]
    }


@router.post("/hospitals/{hospital_id}/doctors/{doctor_user_id}/attest")
def attest_doctor(
    hospital_id: str,
    doctor_user_id: str,
    user: User = Depends(require_roles(UserRole.HOSPITAL_ADMIN)),
    db: Session = Depends(get_db),
):
    admin_membership = (
        db.query(HospitalMembership)
        .filter(
            HospitalMembership.hospital_id == hospital_id,
            HospitalMembership.user_id == user.id,
            HospitalMembership.status == "active",
        )
        .first()
    )
    hospital = db.get(Hospital, hospital_id)
    if admin_membership is None or hospital is None or hospital.verification_status != VerificationStatus.VERIFIED:
        raise api_error(403, "forbidden", "Only admins of a verified hospital can attest doctors.")
    membership = (
        db.query(HospitalMembership)
        .filter(
            HospitalMembership.hospital_id == hospital_id,
            HospitalMembership.user_id == doctor_user_id,
            HospitalMembership.membership_role == "doctor",
        )
        .first()
    )
    if membership is None:
        raise api_error(404, "not_found", "This doctor is not linked to your hospital.")
    membership.attested_at = now()
    membership.attested_by = user.id
    audit(db, action="doctor.attested", actor_user_id=user.id, entity_type="user", entity_id=doctor_user_id)
    return {"ok": True}


@router.post("/doctors/me/verification")
def submit_doctor_verification(
    payload: DoctorVerificationSubmit,
    user: User = Depends(require_roles(UserRole.DOCTOR)),
    db: Session = Depends(get_db),
):
    profile = user.doctor_profile
    if profile is None:
        profile = DoctorProfile(
            user_id=user.id,
            medical_registration_number=payload.medical_registration_number,
            registration_council=payload.registration_council,
            verification_status=VerificationStatus.PENDING,
        )
        db.add(profile)
    else:
        profile.medical_registration_number = payload.medical_registration_number
        profile.registration_council = payload.registration_council
        profile.registration_year = payload.registration_year
        profile.specialization = payload.specialization
    if payload.hospital_id:
        membership = (
            db.query(HospitalMembership)
            .filter(
                HospitalMembership.hospital_id == payload.hospital_id,
                HospitalMembership.user_id == user.id,
            )
            .first()
        )
        if membership is None:
            db.add(
                HospitalMembership(
                    hospital_id=payload.hospital_id,
                    user_id=user.id,
                    membership_role="doctor",
                    status="invited",
                )
            )
    existing = (
        db.query(VerificationRequest)
        .filter(
            VerificationRequest.subject_type == "doctor",
            VerificationRequest.subject_id == user.id,
            VerificationRequest.status.in_([VerificationStatus.PENDING, VerificationStatus.UNDER_REVIEW]),
        )
        .first()
    )
    if existing is None:
        db.add(
            VerificationRequest(
                subject_type="doctor",
                subject_id=user.id,
                submitted_by=user.id,
                status=VerificationStatus.PENDING,
            )
        )
    audit(db, action="doctor.verification_submitted", actor_user_id=user.id, entity_type="user", entity_id=user.id)
    return {"ok": True, "status": profile.verification_status}


@router.get("/doctors/me")
def doctor_profile(user: User = Depends(require_roles(UserRole.DOCTOR)), db: Session = Depends(get_db)):
    profile = user.doctor_profile
    memberships = active_memberships(user, db)
    return {
        "verification_status": profile.verification_status if profile else "pending",
        "registration_number": profile.medical_registration_number if profile else None,
        "council": profile.registration_council if profile else None,
        "specialization": profile.specialization if profile else None,
        "memberships": [
            {"hospital_id": h.id, "hospital": h.name, "role": m.membership_role} for m, h in memberships
        ],
    }
