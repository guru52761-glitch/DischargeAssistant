"""Development seed: demo accounts for every role, one verified hospital, a verified doctor,
and a synthetic sample discharge document. Runs on startup only when APP_ENV=development and
SEED_DEMO_DATA=true. It only ADDS missing demo data and never modifies existing rows.

    python -m app.seed               # same as startup: add missing demo data
    python -m app.cli reset-demo     # also reset the 4 demo accounts' password and MFA

Never use these accounts in production.
"""

from __future__ import annotations

import os
from datetime import datetime, timezone

from sqlalchemy import select

from app.agents.base import LLMClient
from app.core.config import get_settings
from app.core.encryption import get_encryptor
from app.core.logging import get_logger
from app.core.security import hash_password, verify_password
from app.db.base import Base
from app.db.models.documents import DischargeDocument
from app.db.models.enums import (
    ConsentType,
    DocumentStatus,
    JobStatus,
    MembershipRole,
    MembershipStatus,
    UserRole,
    VerificationStatus,
)
from app.db.models.identity import Consent, PatientProfile, User
from app.db.models.pipeline import PipelineJob
from app.db.models.verification import DoctorProfile, Hospital, HospitalMembership
from app.db.session import SessionLocal, engine
from app.pipeline.orchestrator import enqueue_document_pipeline, run_full_pipeline_for_document
from app.services.sample import SAMPLE_DISCHARGE_TEXT
from app.services.storage import get_storage

logger = get_logger(__name__)

DEMO_ACCOUNTS = [
    {"role": "patient", "email": "patient@example.com", "name": "Demo Patient"},
    {"role": "doctor", "email": "doctor@example.com", "name": "Dr. Asha Rao"},
    {"role": "hospital_admin", "email": "hospadmin@example.com", "name": "Meera Nair"},
    {"role": "platform_admin", "email": "admin@example.com", "name": "Platform Admin"},
]
DEMO_HOSPITAL_REG = "KA-DEMO-001"


def demo_password() -> str:
    """Shared password for the synthetic demo accounts (override with DEMO_PASSWORD)."""
    return os.environ.get("DEMO_PASSWORD") or "DemoPass@2026"


def usable_demo_accounts() -> list[dict]:
    """Demo accounts that can currently sign in with the demo password (no MFA)."""
    out = []
    with SessionLocal() as db:
        for acct in DEMO_ACCOUNTS:
            u = db.scalar(select(User).where(User.email == acct["email"]))
            if u and u.mfa_secret is None and verify_password(demo_password(), u.password_hash):
                out.append(acct)
    return out


def seed(reset_demo_credentials: bool = False) -> None:
    """Ensure demo data exists. Safe to call repeatedly."""
    Base.metadata.create_all(bind=engine)
    enc = get_encryptor()
    now = datetime.now(timezone.utc)
    doc_to_process = None

    with SessionLocal() as db:
        users: dict[str, User] = {}
        for acct in DEMO_ACCOUNTS:
            u = db.scalar(select(User).where(User.email == acct["email"]))
            if u is None:
                u = User(
                    email=acct["email"],
                    password_hash=hash_password(demo_password()),
                    full_name=enc.encrypt_text(acct["name"]) or "",
                    role=UserRole(acct["role"]),
                    email_verified_at=now,
                )
                db.add(u)
                db.flush()
                db.add(Consent(user_id=u.id, consent_type=ConsentType.TERMS, version="v1", granted_at=now))
                db.add(Consent(user_id=u.id, consent_type=ConsentType.DATA_PROCESSING, version="v1", granted_at=now))
            elif reset_demo_credentials:
                u.password_hash = hash_password(demo_password())
                u.mfa_secret = None
                u.is_active = True
                u.email_verified_at = u.email_verified_at or now
            users[acct["role"]] = u
        db.flush()

        patient_profile = db.scalar(select(PatientProfile).where(PatientProfile.user_id == users["patient"].id))
        if patient_profile is None:
            patient_profile = PatientProfile(user_id=users["patient"].id, preferred_language="en-IN", timezone="Asia/Kolkata")
            db.add(patient_profile)
            db.flush()

        hospital = db.scalar(select(Hospital).where(Hospital.registration_number == DEMO_HOSPITAL_REG))
        if hospital is None:
            hospital = Hospital(
                name="City General Hospital (Demo)",
                registration_number=DEMO_HOSPITAL_REG,
                registration_authority="Karnataka Health Authority (demo)",
                city="Mandya",
                state="Karnataka",
                contact_email="contact@citygeneral.example.com",
                verification_status=VerificationStatus.VERIFIED,
                verified_at=now,
                verified_by=users["platform_admin"].id,
                requires_doctor_signoff=True,
            )
            db.add(hospital)
            db.flush()

        for role, m_role in (("hospital_admin", MembershipRole.HOSPITAL_ADMIN), ("doctor", MembershipRole.DOCTOR)):
            exists = db.scalar(
                select(HospitalMembership).where(
                    HospitalMembership.hospital_id == hospital.id, HospitalMembership.user_id == users[role].id
                )
            )
            if exists is None:
                db.add(
                    HospitalMembership(
                        hospital_id=hospital.id,
                        user_id=users[role].id,
                        membership_role=m_role,
                        status=MembershipStatus.ACTIVE,
                    )
                )

        if db.get(DoctorProfile, users["doctor"].id) is None:
            db.add(
                DoctorProfile(
                    user_id=users["doctor"].id,
                    medical_registration_number="KMC-DEMO-12345",
                    registration_council="Karnataka Medical Council (demo)",
                    registration_year=2015,
                    specialization="General Medicine",
                    verification_status=VerificationStatus.VERIFIED,
                    verified_at=now,
                    verified_by=users["platform_admin"].id,
                )
            )

        has_doc = db.scalar(select(DischargeDocument.id).where(DischargeDocument.patient_id == patient_profile.id))
        if has_doc is None:
            data = SAMPLE_DISCHARGE_TEXT.encode("utf-8")
            storage_key, sha256 = get_storage().save_encrypted(data, prefix="docs")
            doc = DischargeDocument(
                patient_id=patient_profile.id,
                hospital_id=hospital.id,
                uploaded_by=users["doctor"].id,
                original_filename=enc.encrypt_text("Sample discharge summary (synthetic)") or "",
                storage_key=storage_key,
                mime_type="text/plain",
                sha256=sha256,
                status=DocumentStatus.UPLOADED,
            )
            db.add(doc)
            db.flush()
            enqueue_document_pipeline(db, doc.id)
            doc_to_process = doc.id
        db.commit()

    if doc_to_process is not None:
        # Process the sample with the deterministic rule engine (fast, offline, reproducible)
        rules_client = LLMClient(get_settings().model_copy(update={"llm_provider": "mock"}))
        with SessionLocal() as db:
            try:
                run_full_pipeline_for_document(db, doc_to_process, llm=rules_client)
                for job in db.scalars(select(PipelineJob).where(PipelineJob.document_id == doc_to_process)).all():
                    job.status = JobStatus.SUCCEEDED
                db.commit()
            except Exception as exc:
                logger.error("Sample document processing failed", extra={"extra_data": {"err": type(exc).__name__}})


if __name__ == "__main__":
    seed()
    print("Demo data ready. Accounts:", ", ".join(a["email"] for a in DEMO_ACCOUNTS))
    print("Password:", demo_password())
