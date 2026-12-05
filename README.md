# Discharge Assistant AI

> Making hospital discharge instructions simple, clear and actionable.
> *Simplifying healthcare, one discharge at a time.*

**Status:** Working MVP (Phases 1–5 of the roadmap implemented). Synthetic demo data only.
**Context:** IGNITE 2.0 Innovation Competition · Track 02 – LOKI · PES College of
Engineering, Mandya · 14 December 2026.
**Disclaimer:** Proposed platform. No proven clinical outcomes are claimed.

---

## 1. The problem

After a stressful hospital stay, the discharge document patients receive is often the
hardest part of recovery to use:

- Medical terminology is difficult to decode.
- Prescription details and timing are easy to miss.
- Follow-up instructions can disappear at home.
- Warning signs and precautions remain unclear.

## 2. The solution

One discharge document becomes a guided recovery plan. The system keeps the original
medical information and makes the next step easier to see.

| Step | Name | What happens |
|------|------|--------------|
| 01 | **Upload** | Patient (or hospital staff) uploads a PDF or image |
| 02 | **Extract** | PyMuPDF / OCR reads the text |
| 03 | **Understand** | AI identifies what matters (medications, follow-ups, precautions, warning signs) |
| 04 | **Verify** | Agents check every item against the source; unclear items go to review |
| 05 | **Act** | Patient dashboard for recovery: schedule, reminders, Q&A, voice assistant |

### What makes it different

| Traditional discharge document | Discharge Assistant AI |
|---|---|
| Dense and static | Structured and actionable |
| Easy to misread | Medication details anchored to source |
| Questions require searching elsewhere | Answers from verified uploaded content |
| Unclear details stay unclear | Uncertainty is flagged, not guessed |

The innovation is the **control loop**: five single-purpose agents with a verification
gate and a professional-review path. It is not a generic chatbot. See
[ARCHITECTURE.md](ARCHITECTURE.md).

## 3. Requirements

### 3.1 Functional requirements

| ID | Requirement |
|----|-------------|
| FR-1 | Users can upload a discharge document as PDF or image (JPEG/PNG). |
| FR-2 | The system extracts text with PyMuPDF (digital PDFs) and OCR (scans/images). |
| FR-3 | The system identifies diagnoses, medications (name, dose, route, frequency, duration), follow-up appointments, precautions, diet/activity instructions, and warning signs. |
| FR-4 | Every extracted item stores a reference to its source location in the document. |
| FR-5 | Medical text is explained in simple language. The original wording stays viewable next to the explanation. |
| FR-6 | Prescribed medication timing is organized into a daily schedule. |
| FR-7 | Follow-ups and precautions are listed and can trigger reminders (Web Push). |
| FR-8 | A verification gate checks all outputs against the source. Missing or conflicting details are flagged, never guessed. |
| FR-9 | Flagged items are routed to professional review by a verified doctor of the linked hospital, or shown as "unclear, ask your care team" when no reviewer exists. |
| FR-10 | Patients can ask questions in text, and by voice through the HeyKoala Web Call API. Answers come only from verified content. |
| FR-11 | Hospitals and doctors register and are verified before they can review or publish documents (see [SECURITY.md](SECURITY.md)). |
| FR-12 | All access to patient data is authenticated, authorized by role, and audit-logged. |

### 3.2 Non-functional requirements

| ID | Requirement |
|----|-------------|
| NFR-1 | **Traceability:** no patient-facing content without a source span. |
| NFR-2 | **Safety:** the assistant gives no diagnosis or new medical advice. Warning-sign questions are escalated to "contact your doctor / emergency services". |
| NFR-3 | **Privacy:** PHI encrypted in transit (TLS) and at rest. No PHI in logs or in voice-call `metadata`. |
| NFR-4 | **Latency:** the HeyKoala agent-config webhook responds in under 10 s (hard limit from the API). Target is under 1 s. |
| NFR-5 | **Accessibility:** mobile-first, large readable text, WCAG 2.1 AA target. |
| NFR-6 | **Modularity:** OCR engine, LLM provider, and voice STT/LLM/TTS are swappable through configuration. |
| NFR-7 | **Deployability:** runs as a web application (React SPA + FastAPI + PostgreSQL). |

### 3.3 Out of scope for the MVP (future scope)

Hospital-system (EHR/HIS) integration, native mobile app, hospital-specific templates,
full multilingual UI. Voice assistance and multilingual speech are planned as early
extensions, because the voice API is already available (see roadmap Phase 5).

## 4. Users and roles

| Role | Description |
|------|-------------|
| **Patient** | Uploads or receives their discharge document, uses the dashboard and assistant. |
| **Doctor** | Verified clinician linked to a verified hospital. Reviews flagged items and approves outputs. |
| **Hospital admin** | Manages a verified hospital's doctors and uploads documents on behalf of patients. |
| **Platform admin** | Operates the platform and verifies hospitals and doctors. |

## 5. Technology stack

React + Tailwind CSS · Python + FastAPI · LLM API + agent orchestration ·
Tesseract or PaddleOCR + PyMuPDF · PostgreSQL · Web Push Notifications ·
HeyKoala voice (Web Call API + `@heykoalaai/client`).

## 6. Running the app

```bash
# one-time setup
cd backend && python3 -m venv .venv && . .venv/bin/activate && pip install -e ".[dev]" && cd ..
cd frontend && npm install && cd ..
cp .env.example .env

# start everything (API :8000 + web :5180), then open http://localhost:5180
make dev            # or: python3 scripts/dev.py
```

Demo accounts (development only) are listed on the sign-in page and can be filled in with one
click. All seeded documents are **synthetic**. See [SETUP.md](SETUP.md) for PostgreSQL, OCR,
voice and production notes, and [backend/README.md](backend/README.md) for the API map.

## 7. Documentation

| Document | Contents |
|----------|----------|
| [CLAUDE.md](CLAUDE.md) | Rules and orientation for AI-assisted development |
| [ARCHITECTURE.md](ARCHITECTURE.md) | System architecture, agents, discharge workflow |
| [DATABASE_SCHEMA.md](DATABASE_SCHEMA.md) | Data model |
| [FOLDER_STRUCTURE.md](FOLDER_STRUCTURE.md) | Repository layout |
| [SECURITY.md](SECURITY.md) | Auth, roles, doctor/hospital verification, privacy |
| [API_INTEGRATION.md](API_INTEGRATION.md) | HeyKoala voice integration and internal API |
| [SETUP.md](SETUP.md) | Environment setup |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Workflow, conventions, testing strategy |
| [DEVELOPMENT_ROADMAP.md](DEVELOPMENT_ROADMAP.md) | Phased roadmap |

## 8. Pilot and business model

- **Pilot path:** start with anonymized sample discharge documents and clinician-reviewed outputs.
- **Expected impact:** better understanding, clearer medication awareness, easier
  access, stronger follow-up management.
- **Revenue model:** B2B subscriptions for hospitals and clinics. Expansion through SaaS
  licensing and enterprise integration services. Optional premium patient assistance features.
