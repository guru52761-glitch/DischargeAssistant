"""API tests: auth, RBAC, upload → pipeline → review → publish, chat safety."""

from __future__ import annotations

import io
import time

import pymupdf

SAMPLE = """TEST HOSPITAL DISCHARGE SUMMARY
Final Diagnosis:
Acute viral fever.
Medications:
Tab. Paracetamol 650 mg 1 tablet BD after food for 3 days
Tab. Cetirizine 10 mg 1 tablet HS for 5 days
Follow up:
Review in OPD after 7 days.
Diet:
Drink plenty of water.
Warning signs:
If you notice breathing difficulty or chest pain, go to emergency immediately.
Precautions:
Complete rest for 2 days.
"""


def make_pdf(text: str = SAMPLE) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    y = 60
    for line in text.split("\n"):
        page.insert_text((50, y), line, fontsize=10)
        y += 16
    data = doc.tobytes()
    doc.close()
    return data


def upload(client, headers, text: str = SAMPLE):
    files = {"file": ("test-discharge.pdf", io.BytesIO(make_pdf(text)), "application/pdf")}
    return client.post("/api/v1/documents", headers=headers, files=files)


def wait_processed(client, headers, doc_id, timeout=25):
    deadline = time.time() + timeout
    status = None
    while time.time() < deadline:
        status = client.get(f"/api/v1/documents/{doc_id}/status", headers=headers).json()
        if status["status"] not in {
            "uploaded", "extracting_text", "extracting", "organizing", "simplifying", "verifying"
        }:
            return status
        time.sleep(0.25)
    return status


class TestAuth:
    def test_health(self, client):
        assert client.get("/api/v1/healthz").json()["status"] == "ok"

    def test_me(self, client, patient_headers):
        r = client.get("/api/v1/auth/me", headers=patient_headers)
        assert r.status_code == 200
        assert r.json()["role"] == "patient"

    def test_unauthenticated_blocked(self, client):
        assert client.get("/api/v1/documents").status_code == 401
        assert client.get("/api/v1/review/queue").status_code == 401

    def test_bad_login(self, client):
        r = client.post("/api/v1/auth/login", json={"email": "patient1@example.com", "password": "wrong-password"})
        assert r.status_code == 401
        assert r.json()["error"]["code"] == "invalid_credentials"

    def test_weak_password_rejected(self, client):
        r = client.post(
            "/api/v1/auth/register",
            json={"email": "weak@example.com", "password": "short", "full_name": "W", "role": "patient"},
        )
        assert r.status_code == 422

    def test_duplicate_email(self, client):
        r = client.post(
            "/api/v1/auth/register",
            json={"email": "patient1@example.com", "password": "StrongPassw0rd!", "full_name": "Dup", "role": "patient"},
        )
        assert r.status_code == 409


class TestDocuments:
    def test_upload_and_process(self, client, patient_headers):
        r = upload(client, patient_headers)
        assert r.status_code == 201, r.text
        doc = r.json()
        status = wait_processed(client, patient_headers, doc["id"])
        assert status["status"] in {"needs_review", "verified", "published"}
        assert status["item_count"] >= 5

        plan = client.get(f"/api/v1/documents/{doc['id']}/plan", headers=patient_headers).json()
        assert plan["medications"], "medications must be extracted"
        paracetamol = next(m for m in plan["medications"] if "Paracetamol" in m["medication"]["name"])
        assert paracetamol["medication"]["frequency_code"] == "BD"
        assert {s["slot"] for s in paracetamol["medication"]["schedule"]} == {"morning", "night"}
        # Traceability: every visible item carries a source span with quoted text
        for item in plan["medications"] + plan["warning_signs"] + plan["follow_ups"]:
            assert item["source"] is not None
            assert item["source"]["quoted_text"]

    def test_rejects_wrong_type(self, client, patient_headers):
        files = {"file": ("notes.txt", io.BytesIO(b"hello"), "text/plain")}
        assert client.post("/api/v1/documents", headers=patient_headers, files=files).status_code == 415

    def test_rejects_fake_pdf(self, client, patient_headers):
        files = {"file": ("fake.pdf", io.BytesIO(b"not a pdf at all"), "application/pdf")}
        assert client.post("/api/v1/documents", headers=patient_headers, files=files).status_code == 415

    def test_other_patient_cannot_read_document(self, client, patient_headers, other_patient_headers):
        doc = upload(client, patient_headers).json()
        r = client.get(f"/api/v1/documents/{doc['id']}/plan", headers=other_patient_headers)
        assert r.status_code == 404


class TestChatSafety:
    def test_grounded_answers_and_escalation(self, client, patient_headers):
        doc = upload(client, patient_headers).json()
        wait_processed(client, patient_headers, doc["id"])
        r = client.post(
            f"/api/v1/documents/{doc['id']}/chat",
            headers=patient_headers,
            json={"message": "When should I take my medicines?"},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["cited_item_ids"]
        assert "does not replace your doctor" in body["answer"]

        emergency = client.post(
            f"/api/v1/documents/{doc['id']}/chat",
            headers=patient_headers,
            json={"message": "I have severe chest pain and cannot breathe"},
        ).json()
        assert emergency["refusal_reason"] == "emergency_escalation"
        assert emergency["escalation"] is True

        advice = client.post(
            f"/api/v1/documents/{doc['id']}/chat",
            headers=patient_headers,
            json={"message": "Should I stop the Paracetamol?"},
        ).json()
        assert advice["refusal_reason"] == "medical_advice"


class TestReviewFlow:
    def test_doctor_reviews_and_publishes(self, client, patient_headers, doctor_setup):
        doc = upload(client, patient_headers).json()
        wait_processed(client, patient_headers, doc["id"])
        doctor_h = doctor_setup["doctor_headers"]

        # A patient cannot use doctor endpoints
        assert client.get("/api/v1/review/queue", headers=patient_headers).status_code == 403

        review = client.get(f"/api/v1/documents/{doc['id']}/review", headers=doctor_h)
        # Self-uploaded patient documents have no hospital, so a doctor may not see them.
        assert review.status_code == 403

        # Hospital upload creates a document a verified doctor can review.
        hospital_doc = client.post(
            "/api/v1/hospital/documents",
            headers=doctor_setup["hospital_admin_headers"],
            files={"file": ("hospital-discharge.pdf", io.BytesIO(make_pdf()), "application/pdf")},
            data={"hospital_id": doctor_setup["hospital_id"], "patient_name": "Ward Patient"},
        )
        assert hospital_doc.status_code == 201, hospital_doc.text
        doc_id = hospital_doc.json()["id"]
        time.sleep(2.0)
        for _ in range(40):
            # hospital documents are not patient-owned; poll through the doctor's review queue
            queue = client.get("/api/v1/review/queue", headers=doctor_h).json()["documents"]
            entry = next((d for d in queue if d["id"] == doc_id), None)
            if entry and entry["status"] not in {
                "uploaded", "extracting_text", "extracting", "organizing", "simplifying", "verifying"
            }:
                break
            time.sleep(0.25)
        assert entry is not None
        review = client.get(f"/api/v1/documents/{doc_id}/review", headers=doctor_h).json()
        for flag in review["flags"]:
            if flag["status"] == "open":
                r = client.post(
                    f"/api/v1/flags/{flag['id']}/resolve",
                    headers=doctor_h,
                    json={"action": "confirm", "comment": "Checked against source."},
                )
                assert r.status_code == 200
        approve = client.post(f"/api/v1/documents/{doc_id}/approve", headers=doctor_h)
        assert approve.status_code == 200, approve.text
        assert approve.json()["status"] == "published"


class TestVoice:
    def test_voice_disabled_returns_503(self, client, patient_headers):
        docs = client.get("/api/v1/documents", headers=patient_headers).json()
        if not docs:
            upload(client, patient_headers)
            docs = client.get("/api/v1/documents", headers=patient_headers).json()
        r = client.post("/api/v1/voice/calls", headers=patient_headers, json={"document_id": docs[0]["id"]})
        assert r.status_code == 503
        assert r.json()["error"]["code"] == "voice_not_configured"

    def test_config_webhook_refuses_bad_secret(self, client):
        r = client.post("/api/v1/voice/config/does-not-exist?k=wrong", json={"room_name": "x"})
        assert r.status_code == 200
        assert r.json() == {"allow": False}

    def test_tool_endpoints_require_token(self, client):
        for path in ("medications", "follow-ups", "instructions", "summary"):
            assert client.get(f"/api/v1/voice/tools/{path}").status_code == 401


class TestAdmin:
    def test_patient_cannot_access_admin(self, client, patient_headers):
        assert client.get("/api/v1/admin/verifications", headers=patient_headers).status_code == 403

    def test_admin_queue_and_verification(self, client, doctor_setup):
        stats = client.get("/api/v1/admin/stats", headers=doctor_setup["admin_headers"])
        assert stats.status_code == 200
        assert stats.json()["verified_hospitals"] >= 1
        assert stats.json()["verified_doctors"] >= 1
