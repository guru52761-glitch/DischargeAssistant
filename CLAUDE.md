# CLAUDE.md — Discharge Assistant AI

This is the main instruction file for Claude Code sessions in this repository.
Read it fully before doing any work. The other Markdown files are the detailed
specification; this file tells you how to use them and what rules are non-negotiable.

---

## 1. What this project is

**Discharge Assistant AI** turns a hospital discharge document (PDF or image) into a
guided, patient-friendly recovery plan: plain-language explanations, a medication
schedule, follow-up appointments, precautions and warning signs, and an assistant
(text and voice) that answers questions **only from verified content of the uploaded
document**.

- Origin: IGNITE 2.0 Innovation Competition, Track 02 – LOKI, PES College of
  Engineering, Mandya. Presentation date: **14 December 2026**.
- Positioning: *"The innovation is the control loop, not a generic chatbot."*
  The source document is always the anchor. Uncertainty is **flagged, not guessed**.
- Status: **Proposed platform. No proven clinical outcomes are claimed.**

## 2. Current repository status

**Working MVP.** Phases 1–5 of `DEVELOPMENT_ROADMAP.md` are implemented:

- `backend/` — FastAPI, SQLAlchemy, five-agent pipeline, review, chat, voice webhooks,
  AES-256-GCM encrypted storage, JWT + Argon2id auth, pytest suite.
- `frontend/` — React + Tailwind SPA (patient dashboard, source-highlighted plan,
  assistant, doctor review, hospital console, admin verification queue).
- `scripts/dev.py` + `Makefile` — one-command local environment with synthetic seed data.

Everything runs with `make dev`. LLM/OCR/voice are swappable and default to offline-safe
implementations (`LLM_PROVIDER=mock`, deterministic agents) so no external call is needed
for the core demo. Voice needs `HEYKOALA_API_KEY` + a public HTTPS tunnel (SETUP.md §5).

## 3. Documentation map

| File | Read it when you need… |
|------|------------------------|
| `README.md` | Project overview, problem, requirements, scope |
| `ARCHITECTURE.md` | System layers, five-agent control loop, discharge workflow, state machine |
| `DATABASE_SCHEMA.md` | PostgreSQL tables, columns, relationships, enums |
| `FOLDER_STRUCTURE.md` | Where code goes (backend / frontend / tests) |
| `SECURITY.md` | Authentication, roles, doctor & hospital verification, PHI handling |
| `API_INTEGRATION.md` | HeyKoala Web Call API, agent-config webhook, tools, call events, client SDK, and the proposed internal API |
| `SETUP.md` | Environment variables, local setup, external services |
| `CONTRIBUTING.md` | Git workflow, coding conventions, **testing strategy** |
| `DEVELOPMENT_ROADMAP.md` | Phased plan and exit criteria |

The source documents these files were written from live **outside** this folder
(on the Desktop): `DISCHARGE-ASSISTANT-AI.pptx`, `HeyKoala_API_Integration_Guide (3).pdf`,
and `Web Call API — Integration Guide (1).pdf`. If something here conflicts with
those sources, the sources win. Tell the user and fix the docs.

## 4. Non-negotiable rules

### 4.1 External APIs and credentials
1. **Never invent external API endpoints, fields, or behaviour.** The only documented
   external endpoint is `POST https://worker.heykoala.ai/webCall`. Everything else
   about HeyKoala must come from `API_INTEGRATION.md`. If something is undocumented
   (e.g. the recording fetch API or the call-event payload shape), say so. Do not guess.
2. **Never write real credentials** into code, docs, tests, fixtures, or commits. Use
   environment variables (see `SETUP.md`) and placeholders like `<your-api-key>`.
3. The HeyKoala `X-API-Key` is **backend-only**. It must never reach the browser.

### 4.2 Medical safety
4. Every piece of patient-facing content must trace back to a **source span** in the
   uploaded document (page + text offsets or bounding box). No source means it is not shown.
5. Agents must **never fabricate** medication names, doses, frequencies, dates, or
   instructions. Missing, ambiguous, or conflicting details become `review_flags` and go to
   professional review (or are shown as "unclear, ask your care team").
6. The patient assistant (text or voice) answers **only from verified content** of
   that patient's documents. It gives no diagnosis or new medical advice. For emergency or
   warning-sign language it directs the patient to contact their doctor or emergency services.
7. Show the disclaimer "This assistant explains your discharge document. It does not
   replace your doctor." in every patient-facing assistant surface.

### 4.3 Privacy
8. Treat all document content, extracted data, transcripts, and patient identifiers as
   **PHI**. Do not log it. Do not put it in HeyKoala `metadata`. Do not send it to any
   third party except the configured AI/OCR/voice providers, and only as needed.
9. Use only **anonymized or synthetic** discharge documents in tests, fixtures, and demos.

## 5. Technology stack (from the project deck)

| Layer | Choice |
|-------|--------|
| Frontend | React + Tailwind CSS |
| Backend | Python + FastAPI |
| AI | LLM API + agent orchestration (document-pipeline LLM provider: **open decision**) |
| OCR + documents | Tesseract **or** PaddleOCR, PyMuPDF |
| Data | PostgreSQL + secure document storage |
| Alerts | Web Push Notifications |
| Voice | HeyKoala Web Call API + `@heykoalaai/client` SDK |

Do not add frameworks outside this list without asking the user.

## 6. How to work in this repo

- Before changing behaviour, read the relevant spec file. When the code and the spec
  disagree, update both in the same change.
- Keep the five-agent pipeline boundaries intact (see `ARCHITECTURE.md` §4). Each agent
  has one job and a typed input/output contract.
- The HeyKoala agent-config webhook must reply **within 10 seconds**. It must only read
  precomputed, verified data. Never run OCR or the document-pipeline LLM inside it.
- Write tests along with code (see `CONTRIBUTING.md` → Testing strategy). Tests must
  not call real external APIs. Mock HeyKoala, OCR and LLM providers.
- Do not commit or push unless the user asks. Never commit `.env` files.

## 7. Open decisions (ask the user rather than assuming)

- LLM provider/model for the document pipeline (Extraction/Organization/Simplification/Verification agents).
- Tesseract vs PaddleOCR as the primary OCR engine.
- Document storage backend (local encrypted volume vs S3-compatible object storage).
- Email/SMS provider for verification and notifications.
- Whether voice transcripts are persisted (needs patient consent design).
- Hosting/deployment target.

## 8. Commands

```bash
make dev            # backend :8000 + frontend :5180 (health-checked)
make test           # backend pytest + frontend vitest
make lint           # ruff + tsc --noEmit
make worker         # pipeline worker (optional; uploads also process inline)
make migrate        # alembic upgrade head (PostgreSQL deployments)
make seed           # idempotent synthetic demo seed
```
Backend tests: `cd backend && .venv/bin/pytest`. Frontend: `cd frontend && npm test`.
