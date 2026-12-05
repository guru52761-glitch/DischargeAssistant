# Development Roadmap — Discharge Assistant AI

Each phase ends with a demonstrable result and explicit exit criteria. Do not start a
phase until the previous phase's exit criteria are met, unless the team decides otherwise.

**Key date:** IGNITE 2.0 presentation, **14 December 2026**. The MVP demo track
(Phases 1–4, with a reduced Phase 2) is the priority for that date. Phases 5+ can be
demoed as early previews if time allows.

| Phase | Name | Outcome | Status |
|-------|------|---------|--------|
| 0 | Documentation & design | This doc set | ✅ |
| 1 | Foundations | Repo skeleton, DB, auth, upload | ✅ implemented |
| 2 | Hospital & doctor verification | Verified organizations and clinicians | ✅ implemented |
| 3 | Document pipeline + five agents | Upload → verified, traceable items | ✅ implemented (deterministic baseline + LLM hook) |
| 4 | Patient dashboard, review & reminders | The usable recovery plan | ✅ implemented |
| 5 | Patient assistant: text + voice | Grounded Q&A, HeyKoala voice calls | ✅ code complete; live voice needs HeyKoala credentials |
| 6 | Hardening & pilot | Security review, evaluation, anonymized pilot | ⏳ next |
| 7 | Future scope | Multilingual, integrations, mobile, templates | ⏳ future |

### Implementation notes (Phases 1–5)

- **Dev database:** SQLite by default so the app runs with no services; PostgreSQL is
  supported via `DATABASE_URL` (`docker compose up -d postgres`). UUIDs are stored as
  strings and enums as text for cross-engine parity; PostgreSQL `ENUM` types from
  `DATABASE_SCHEMA.md` can be introduced when the deployment target is fixed.
- **Document LLM:** `LLM_PROVIDER=mock` (default) uses the deterministic agents
  (section detection, med-line parser, `frequency_map`, glossary simplification,
  verification gate). `LLM_PROVIDER=openai-compatible` + `LLM_BASE_URL`/`LLM_MODEL`
  adds LLM refinement and the simplification-drift cross-check; span validation rejects
  any fabricated item before it can persist.
- **Voice:** full backend (webCall, per-call webhook secret, tool tokens, read-only
  tools, call events) and the `@heykoalaai/client` wrapper are implemented; set
  `HEYKOALA_API_KEY`, `VOICE_ENABLED=true`, `PUBLIC_BASE_URL=<tunnel>` to exercise it.
- **Reminders:** rows are created on publish; Web Push delivery needs VAPID keys.
  Payloads are PHI-free by design.
- **Golden set / red-team evaluation:** the harness and 20-document corpus are still
  Phase 6 work.

---

## Phase 0: Documentation & design ✅
- All Markdown specs written from the project deck and the HeyKoala guides.
- **Exit:** the team agrees on the open decisions listed in `CLAUDE.md` §7, or explicitly defers them.

## Phase 1: Foundations
**Scope**
- Create `backend/` (FastAPI) and `frontend/` (React + Tailwind) per `FOLDER_STRUCTURE.md`.
- `docker-compose.yml` for PostgreSQL, `.env.example`, settings loading.
- Alembic baseline: `users`, `sessions`, `consents`, `patient_profiles`,
  `discharge_documents`, `document_pages`, `pipeline_jobs`, `audit_logs`.
- Auth: register, login, refresh rotation, logout, email verification (stub mailer in dev).
- Encrypted document storage + upload endpoint with validation (type, size, pages, hash).
- Structured PHI-free logging, audit helper, health endpoint.
- CI: lint, type-check, unit tests, secret scan.

**Exit criteria**
- A patient can register, log in, and upload a PDF/image. The file is stored encrypted and
  a `discharge_documents` row with `uploaded` status exists.
- CI green. Log-scrubber test passes.

## Phase 2: Hospital & doctor verification
**Scope**
- Tables: `hospitals`, `hospital_memberships`, `doctor_profiles`,
  `verification_requests`, `verification_documents`.
- Hospital registration + verification document upload. Platform-admin queue + decisions.
- Doctor invitation, registration, licence submission, hospital attestation, admin decision.
- MFA (TOTP) for doctor/admin roles. RBAC + membership scoping helpers.
- *Demo-track reduction:* seed one verified hospital + doctor and build only the admin
  approve/reject UI. The full flow is finished after the demo.

**Exit criteria**
- An unverified doctor cannot access any PHI (tested). A verified doctor sees only their
  hospital's documents (tested). Every decision is audit-logged.

## Phase 3: Document pipeline + five agents
**Scope**
- Text extraction: PyMuPDF for digital PDFs, OCR fallback (Tesseract or PaddleOCR, per
  the decision), word boxes + confidence → `document_pages`.
- Background worker (`pipeline_jobs`, `SKIP LOCKED`) and document status state machine.
- Agents with typed contracts and versioned prompts: Extraction → Organization →
  Simplification → **Verification Gate** (deterministic checks + LLM cross-check).
- Tables: `agent_runs`, `extracted_items`, `source_spans`, `medications`,
  `medication_schedules`, `follow_ups`, `instructions`, `review_flags`.
- `frequency_map.py` with documented rules.
- Golden-set harness (`CONTRIBUTING.md` §3.3) with the first 10 synthetic documents.

**Exit criteria**
- A synthetic document flows from `uploaded` to `verified` or `needs_review`.
- Every item has a valid source span (enforced by test).
- Golden set: **0 fabricated values**, medication recall measured and recorded.

## Phase 4: Patient dashboard, professional review & reminders
**Scope**
- Patient dashboard: "your stay in simple words", today's medicines, follow-ups,
  precautions/diet/activity, **warning signs first**, unclear items, original text on tap.
- Doctor review UI: page image with highlighted span, confirm / correct /
  not-applicable, approve document. Tables: `reviews`.
- Publishing rules (`requires_doctor_signoff`).
- Web Push: service worker, `push_subscriptions`, `reminders` for medication times and
  follow-ups (PHI-free payloads).

**Exit criteria (MVP demo-ready)**
- End-to-end demo: upload a synthetic discharge summary → see the flagged item → doctor
  resolves it → patient dashboard shows the schedule → a push reminder fires.
- Playwright E2E for this path passes.

## Phase 5: Patient Assistance Agent (text + voice)
**Scope**
- Text chat grounded in verified items, with citation enforcement and refusal/escalation policy.
  Table: `chat_messages`.
- HeyKoala voice (strictly per `API_INTEGRATION.md`):
  - `POST /voice/calls` → server-side `POST https://worker.heykoala.ai/webCall`.
  - Config webhook with per-call secret, `room_name` check, `{"allow": false}` refusal,
    response from precomputed data in < 10 s.
  - Read-only tools with per-call tool tokens.
  - Call-event webhook (raw payload storage).
  - Frontend `HeyKoalaCall` integration (status, transcript, error, mute, end).
  - Tables: `voice_calls`, `voice_call_events`, optional `voice_transcripts` (consent-gated).
- Voice consent flow.

**Exit criteria**
- HeyKoala contract tests pass. The voice assistant answers medication and follow-up
  questions from a synthetic document and refuses out-of-scope questions.
- Red-team set: 100% emergency escalation, no cross-patient data access.

## Phase 6: Hardening & pilot readiness
**Scope**
- Security review against `SECURITY.md`. Dependency audit. Rate limits verified.
  Backup/restore test.
- Expand the golden set to 20+ documents and red-team set. Meet the targets in `CONTRIBUTING.md` §3.3.
- Accessibility audit (axe + manual).
- Regulatory/legal review of consent texts and data handling.
- Pilot with **anonymized** documents and **clinician-reviewed outputs** (per deck).

**Exit criteria**
- All safety metrics are at target. Clinician reviewers sign off on pilot outputs. No open
  high-severity security findings.

## Phase 7: Future scope (from the deck)
- **Multilingual support:** UI translation. Sarvam STT `language: "unknown"` for
  mixed-language speech and Sarvam TTS `target_language_code` per patient preference.
  Simplification output in the patient's language (still verified against source).
- **Hospital-system integration** (EHR/HIS). Requires documented, authorized partner APIs.
- **Mobile app.**
- **Voice assistance** expansion beyond the web MVP.
- **Hospital-specific templates** for higher extraction accuracy.
- Business: B2B hospital/clinic subscriptions, SaaS licensing, enterprise integration
  services, optional premium patient features.

---

## Risks and mitigations

| Risk | Mitigation |
|------|-----------|
| LLM fabricates or alters medical details | Verification Gate deterministic checks, 0-fabrication metric, professional review |
| Poor scan quality | OCR confidence flags, "unclear, ask your care team" display, re-upload prompt |
| Voice webhook latency over 10 s | Precomputed config, no LLM/OCR in the webhook, latency test in CI |
| Undocumented HeyKoala behaviour (event payloads, errors, recordings) | Store raw data, parse defensively, do not build on undocumented features |
| Clinician impersonation | Two-step doctor verification + MFA |
| Demo time pressure (14 Dec 2026) | Demo-track reductions in Phase 2. Phases 1–4 prioritized |
