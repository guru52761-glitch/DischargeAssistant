"""Seed demo data: verified hospital, doctor, platform admin, and demo patient
accounts with SYNTHETIC discharge documents (fictional patient, no real PHI).

Development only. Idempotent: skips anything that already exists.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from app.core.config import settings
from app.core.logging import get_logger
from app.core.security import hash_password
from app.db.models import (
    Consent,
    DischargeDocument,
    DoctorProfile,
    Hospital,
    HospitalMembership,
    PatientProfile,
    User,
)
from app.db.session import SessionLocal

logger = get_logger("seed")

DEMO_PASSWORD = "DemoClinic2026!"

HOSPITAL_NAME = "Mandya General Hospital (Demo)"
HOSPITAL_REG = "DEMO-KA-MANDYA-0001"

SAMPLE_TEXT = """MANDYA GENERAL HOSPITAL (DEMO)
DISCHARGE SUMMARY - SYNTHETIC SAMPLE

Patient: Demo Patient  (fictional, for demonstration only)
Age/Sex: 46 / Female
Admitted: 02 Dec 2026
Discharged: 05 Dec 2026

Final Diagnosis:
Acute gastroenteritis with mild dehydration.

Summary:
You were treated for a stomach infection with fluids and medicines.
Your symptoms improved and you are ready to go home.

Medications:
Tab. ORS sachet 1 sachet in 1L water SOS
Tab. Paracetamol 500 mg 1 tablet BD after food for 5 days
Tab. Ondansetron 4 mg 1 tablet TDS before food for 3 days
Tab. Pantoprazole 40 mg 1 tablet OD before food for 7 days

Diet:
Eat soft bland food for 3 days.
Drink 2 to 3 litres of water daily.
Avoid spicy and oily food.

Activity:
Walk short distances and rest well.
Avoid heavy lifting for one week.

Follow up:
Review in OPD after 7 days with Dr. Rao.
Repeat CBC if fever persists.

Warning signs:
If you notice blood in stool, severe abdominal pain or continuous vomiting,
call 108 or come to the emergency department immediately.

Precautions:
Wash hands after using the toilet.
Complete the full course of tablets.
"""


def _make_pdf(lines: list[str]) -> bytes:
    """Render the synthetic discharge text into a real one-page PDF."""
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    y = 56
    for line in lines:
        size = 13 if y == 56 else 9.5
        if line.startswith(("MANDYA", "DISCHARGE")):
            size = 12
        page.insert_text((48, y), line, fontsize=size, fontname="helv")
        y += 14 if line else 9
    pdf_bytes = doc.tobytes()
    doc.close()
    return pdf_bytes


def _get_or_create_user(db, email: str, full_name: str, role: str, verified=True) -> User:
    user = db.query(User).filter(User.email == email).first()
    if user is not None:
        return user
    user = User(
        email=email,
        password_hash=hash_password(DEMO_PASSWORD),
        full_name=full_name,
        role=role,
        email_verified_at=datetime.now(UTC) if verified else None,
    )
    db.add(user)
    db.flush()
    for consent_type in ("terms", "data_processing"):
        db.add(Consent(user_id=user.id, consent_type=consent_type, version="1.0"))
    return user


def seed_demo_data() -> None:
    db = SessionLocal()
    try:
        hospital = db.query(Hospital).filter(Hospital.registration_number == HOSPITAL_REG).first()
        if hospital is None:
            hospital = Hospital(
                name=HOSPITAL_NAME,
                registration_number=HOSPITAL_REG,
                registration_authority="Demo Health Authority (fictional)",
                city="Mandya",
                state="Karnataka",
                contact_email="demo@hospital.example",
                verification_status="verified",
                verified_at=datetime.now(UTC),
                requires_doctor_signoff=True,
            )
            db.add(hospital)
            db.flush()

        admin = _get_or_create_user(db, "platform@demo.dischargeassistant.app", "Platform Admin", "platform_admin")
        hospital_admin = _get_or_create_user(
            db, "hospital@demo.dischargeassistant.app", "Meera Nair", "hospital_admin"
        )
        doctor = _get_or_create_user(db, "doctor@demo.dischargeassistant.app", "Dr. Arjun Rao", "doctor")
        patient = _get_or_create_user(db, "patient@demo.dischargeassistant.app", "Ananya Shetty", "patient")

        for member, role in ((hospital_admin, "hospital_admin"), (doctor, "doctor")):
            if not (
                db.query(HospitalMembership)
                .filter(
                    HospitalMembership.hospital_id == hospital.id,
                    HospitalMembership.user_id == member.id,
                )
                .first()
            ):
                db.add(
                    HospitalMembership(
                        hospital_id=hospital.id,
                        user_id=member.id,
                        membership_role=role,
                        status="active",
                        attested_at=datetime.now(UTC),
                        attested_by=hospital_admin.id if role == "doctor" else None,
                    )
                )

        if doctor.doctor_profile is None:
            db.add(
                DoctorProfile(
                    user_id=doctor.id,
                    medical_registration_number="DEMO-DOC-778812",
                    registration_council="Demo Medical Council (fictional)",
                    registration_year=2012,
                    specialization="General Medicine",
                    verification_status="verified",
                    verified_at=datetime.now(UTC),
                    verified_by=admin.id,
                )
            )

        patient_profile = patient.patient_profile
        if patient_profile is None:
            patient_profile = PatientProfile(user_id=patient.id)
            db.add(patient_profile)
            db.flush()

        # Consent for the voice assistant so the demo can try it once configured.
        if not (
            db.query(Consent)
            .filter(Consent.user_id == patient.id, Consent.consent_type == "voice_assistant")
            .first()
        ):
            db.add(Consent(user_id=patient.id, consent_type="voice_assistant", version="1.0"))

        has_doc = (
            db.query(DischargeDocument)
            .filter(DischargeDocument.patient_id == patient_profile.id, DischargeDocument.deleted_at.is_(None))
            .first()
        )
        db.commit()

        if has_doc is None:
            _create_and_process_sample(patient_profile.id, patient.id, hospital.id)
            logger.info("seed.completed demo users ready")
        else:
            logger.info("seed.skipped sample document exists")
    finally:
        db.close()


def _create_and_process_sample(patient_id: str, uploaded_by: str, hospital_id: str) -> None:
    from app.services.storage import sha256_hex, store_document_file

    db = SessionLocal()
    try:
        pdf_bytes = _make_pdf(SAMPLE_TEXT.split("\n"))
        doc = DischargeDocument(
            patient_id=patient_id,
            hospital_id=hospital_id,
            uploaded_by=uploaded_by,
            original_filename="synthetic-discharge-summary.pdf",
            storage_key="pending",
            mime_type="application/pdf",
            sha256=sha256_hex(pdf_bytes),
            status="uploaded",
            discharge_date=date(2026, 12, 5),
            summary_title="Discharge Summary",
        )
        db.add(doc)
        db.flush()
        doc.storage_key = store_document_file(pdf_bytes, doc.id, doc.original_filename)
        db.commit()
        document_id = doc.id
    finally:
        db.close()

    from app.pipeline.orchestrator import process_document_job

    process_document_job(document_id)
    logger.info("seed.sample_document_processed document_id=%s", document_id)


def demo_accounts() -> list[dict]:
    return [
        {"role": "patient", "email": "patient@demo.dischargeassistant.app"},
        {"role": "doctor", "email": "doctor@demo.dischargeassistant.app"},
        {"role": "hospital_admin", "email": "hospital@demo.dischargeassistant.app"},
        {"role": "platform_admin", "email": "platform@demo.dischargeassistant.app"},
    ]


def demo_password() -> str:
    return DEMO_PASSWORD


__all__ = ["seed_demo_data", "demo_accounts", "demo_password", "SAMPLE_TEXT", "settings", "timedelta"]
