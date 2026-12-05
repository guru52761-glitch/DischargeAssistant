"""Test fixtures. Uses a temporary SQLite DB and storage dir; no network calls."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest

_TMP = Path(tempfile.mkdtemp(prefix="da-tests-"))
os.environ.update(
    {
        "APP_ENV": "test",
        "DATABASE_URL": f"sqlite:///{_TMP / 'test.db'}",
        "DOCUMENT_STORAGE_DIR": str(_TMP / "documents"),
        "SEED_DEMO_DATA": "false",
        "JWT_SECRET": "test-secret-" + "x" * 40,
        "LLM_PROVIDER": "mock",
        "OCR_ENGINE": "tesseract",
        "VOICE_ENABLED": "false",
        "HEYKOALA_API_KEY": "",
        "PUBLIC_BASE_URL": "https://test.example",
    }
)

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c


def _register(client, email, role="patient", **extra):
    payload = {"email": email, "password": "StrongPassw0rd!", "full_name": extra.pop("full_name", "Test Person"), "role": role, **extra}
    r = client.post("/api/v1/auth/register", json=payload)
    assert r.status_code in (200, 201), r.text
    return r.json()


@pytest.fixture(scope="session")
def patient_headers(client):
    data = _register(client, "patient1@example.com", "patient", full_name="Test Patient")
    return {"Authorization": f"Bearer {data['access_token']}"}


@pytest.fixture(scope="session")
def other_patient_headers(client):
    data = _register(client, "patient2@example.com", "patient", full_name="Other Patient")
    return {"Authorization": f"Bearer {data['access_token']}"}


@pytest.fixture(scope="session")
def demo_patient(client):
    """Synthetic demo patient with a processed, published document (test-local seed)."""

    import pymupdf

    from app.core.security import hash_password
    from app.db.models import PatientProfile, User
    from app.db.session import SessionLocal
    from app.services.storage import sha256_hex, store_document_file

    db = SessionLocal()
    try:
        email = "demo.patient@example.com"
        user = db.query(User).filter(User.email == email).first()
        if user is None:
            user = User(
                email=email,
                password_hash=hash_password("DemoClinic2026!"),
                full_name="Demo Patient",
                role="patient",
                email_verified_at=__import__("datetime").datetime.now(__import__("datetime").UTC),
            )
            db.add(user)
            db.flush()
            profile = PatientProfile(user_id=user.id)
            db.add(profile)
            db.commit()
        user_id = user.id
        profile_id = user.patient_profile.id
    finally:
        db.close()

    doc = pymupdf.open()
    page = doc.new_page()
    text = (
        "DISCHARGE SUMMARY\n"
        "Final Diagnosis:\nAcute viral fever.\n"
        "Medications:\nTab. Paracetamol 650 mg 1 tablet BD after food for 3 days\n"
        "Tab. Cetirizine 10 mg 1 tablet HS for 5 days\n"
        "Follow up:\nReview in OPD after 7 days.\n"
        "Warning signs:\nIf you notice breathing difficulty or chest pain, go to emergency immediately.\n"
    )
    y = 60
    for line in text.split("\n"):
        page.insert_text((50, y), line, fontsize=10)
        y += 16
    pdf_bytes = doc.tobytes()
    doc.close()

    db = SessionLocal()
    try:
        from app.db.models import DischargeDocument

        document = DischargeDocument(
            patient_id=profile_id,
            uploaded_by=user_id,
            original_filename="demo-discharge.pdf",
            storage_key="pending",
            mime_type="application/pdf",
            sha256=sha256_hex(pdf_bytes),
            status="uploaded",
        )
        db.add(document)
        db.flush()
        document.storage_key = store_document_file(pdf_bytes, document.id, document.original_filename)
        db.commit()
        document_id = document.id
    finally:
        db.close()

    from app.pipeline.orchestrator import process_document_job

    process_document_job(document_id)
    db = SessionLocal()
    try:
        from app.pipeline.orchestrator import publish

        document = db.get(DischargeDocument, document_id)
        publish(db, document)
        db.commit()
        # grant voice + transcript consent for the contract tests
        from app.db.models import Consent

        for consent_type in ("voice_assistant", "transcript_storage"):
            db.add(Consent(user_id=user_id, consent_type=consent_type, version="1.0"))
        db.commit()
    finally:
        db.close()

    login = client.post("/api/v1/auth/login", json={"email": "demo.patient@example.com", "password": "DemoClinic2026!"})
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    return {"headers": headers, "document_id": document_id, "user_id": user_id}


@pytest.fixture(scope="session")
def admin_headers(client):
    data = _register(client, "admin@example.com", "platform_admin", full_name="Admin")
    return {"Authorization": f"Bearer {data['access_token']}"}


from app.db.session import SessionLocal  # noqa: E402


def _make_platform_admin(client, email: str) -> str:
    """Platform admins cannot self-register; promote directly (test helper)."""
    from app.db.models import User
    from app.db.session import SessionLocal

    data = _register(client, email, "patient", full_name="Platform Admin")
    db = SessionLocal()
    try:
        user = db.get(User, data["user"]["id"])
        user.role = "platform_admin"
        db.commit()
    finally:
        db.close()
    login = client.post("/api/v1/auth/login", json={"email": email, "password": "StrongPassw0rd!"})
    return login.json()["access_token"]


@pytest.fixture(scope="session")
def doctor_setup(client):
    """Verified hospital + doctor with active membership."""
    admin = {"access_token": _make_platform_admin(client, "platform2@example.com"), "user": {}}
    hospital_admin = _register(
        client,
        "hadmin@example.com",
        "hospital_admin",
        full_name="Hospital Admin",
        hospital_name="Test General Hospital",
        hospital_registration_number="TEST-REG-001",
        hospital_registration_authority="Test Authority",
    )
    doctor = _register(
        client,
        "doctor1@example.com",
        "doctor",
        full_name="Dr. Test",
        medical_registration_number="TEST-DOC-1",
        registration_council="Test Council",
    )
    admin_h = {"Authorization": f"Bearer {admin['access_token']}"}
    hadmin_h = {"Authorization": f"Bearer {hospital_admin['access_token']}"}
    doctor_h = {"Authorization": f"Bearer {doctor['access_token']}"}

    from app.db.models import Hospital

    db = SessionLocal()
    try:
        hospital_id = db.query(Hospital).filter(Hospital.registration_number == "TEST-REG-001").one().id
    finally:
        db.close()

    # verify the hospital
    queue = client.get("/api/v1/admin/verifications", headers=admin_h).json()
    hospital_req = next(r for r in queue if r["subject_type"] == "hospital" and r["subject_id"] == hospital_id)
    client.post(f"/api/v1/admin/verifications/{hospital_req['id']}/decision", headers=admin_h, json={"decision": "verified"})

    # doctor joins, hospital attests, admin verifies licence
    client.post(
        "/api/v1/doctors/me/verification",
        headers=doctor_h,
        json={
            "medical_registration_number": "TEST-DOC-1",
            "registration_council": "Test Council",
            "hospital_id": hospital_id,
        },
    )
    client.post(f"/api/v1/hospitals/{hospital_id}/doctors/{doctor['user']['id']}/attest", headers=hadmin_h)
    queue = client.get("/api/v1/admin/verifications", headers=admin_h).json()
    doc_req = next(r for r in queue if r["subject_type"] == "doctor" and r["subject_id"] == doctor["user"]["id"])
    client.post(f"/api/v1/admin/verifications/{doc_req['id']}/decision", headers=admin_h, json={"decision": "verified"})

    return {
        "hospital_id": hospital_id,
        "doctor_headers": doctor_h,
        "hospital_admin_headers": hadmin_h,
        "admin_headers": admin_h,
    }
