# Contributing — Discharge Assistant AI

Read [CLAUDE.md](CLAUDE.md) first. Its non-negotiable rules (no invented APIs, no
secrets, source-anchored outputs, no PHI in logs or fixtures) apply to every contributor,
human or AI.

---

## 1. Git workflow

- `main` is always demo-ready. Work on short-lived branches: `feature/<topic>`,
  `fix/<topic>`, `docs/<topic>`.
- Open a pull request into `main`. At least one teammate reviews it. CI must pass.
- Commit messages are imperative and scoped: `agents: add dose cross-check to verification gate`.
- Never commit `.env`, real credentials, real patient documents, or generated artifacts.
- A change that alters behaviour updates the relevant spec file (`ARCHITECTURE.md`,
  `DATABASE_SCHEMA.md`, `API_INTEGRATION.md`, …) in the **same** PR.

## 2. Coding conventions

### Backend (Python / FastAPI)
- Python 3.12, full type hints, Pydantic models for every request, response, and agent I/O.
- Format/lint: `ruff format` + `ruff check`. Type-check: `mypy` (strict for `agents/`, `voice/`, `core/`).
- Routers stay thin. Logic lives in `services/`, `agents/`, `pipeline/`, `voice/`.
- Every PHI query goes through an ownership/membership-scoped helper. No ad-hoc unscoped queries.
- Use the logging helpers in `core/logging.py` only. Never log request bodies or document text.
- Prompts live in versioned files. Changing one means bumping its version.

### Frontend (React / Tailwind)
- TypeScript, functional components, hooks.
- Lint/format: ESLint + Prettier.
- Accessible by default: semantic HTML, labels, focus states, minimum 16 px body text, color
  contrast at WCAG AA.
- `@heykoalaai/client` is used only inside `features/voice/`.

### Medical-content rules for code
- Never write code that fills in a missing medication field with a "typical" value.
- Any normalization (e.g. "BD" → morning + night) must go through `frequency_map.py`
  with a named rule that is stored with the output.

## 3. Testing strategy

### 3.1 Principles
1. **Safety-critical paths are tested first and most:** the Verification Gate, source-span
   integrity, authorization scoping, and voice webhook validation.
2. **No real external calls in automated tests.** LLM, OCR (except a few integration
   tests with local Tesseract), HeyKoala, email, and Web Push are mocked behind their interfaces.
3. **Only synthetic or anonymized documents** are used as fixtures.
4. Tests are deterministic. LLM outputs in unit tests come from recorded fixtures.

### 3.2 Test layers

| Layer | Tooling (proposed) | What it covers |
|-------|-------------------|----------------|
| Unit | `pytest` | Frequency mapping, date parsing, span checks, number cross-checks, state-machine transitions, permission helpers, config builder, log scrubber |
| Agent contract | `pytest` + Pydantic | Each agent's input/output validates against `agents/contracts.py`. Malformed LLM output is rejected and retried |
| Integration | `pytest` + test PostgreSQL (Docker) | Upload → pipeline (mocked LLM) → flags → review → publish. Alembic migrations apply cleanly |
| OCR integration | `pytest` with local Tesseract | Scanned synthetic fixtures produce text and word boxes. Low-quality scans produce `low_ocr_confidence` |
| API | FastAPI `TestClient` / `httpx` | Auth flows, RBAC matrix (SECURITY §3), error format, rate limits |
| HeyKoala contract | `pytest` + `respx` | Our `/webCall` request matches API_INTEGRATION A2 exactly (headers, required fields, no PHI in `metadata`). Our config response contains only documented fields with valid values (A3–A9). `{"allow": false}` on a bad secret or room. Config response time is well under 10 s |
| Voice tools | API tests | Tool token scope (wrong or expired token gets 401, other patient's data can never be reached), only verified items returned, `unclear` list populated from open flags |
| Frontend | Vitest + React Testing Library | Dashboard rendering, warning signs shown first, unclear-item display, voice UI state mapping from `status` events (with a mocked `HeyKoalaCall`) |
| End-to-end | Playwright | Patient upload → dashboard. Doctor review → publish. Admin verifies hospital → doctor |
| Accessibility | axe (Playwright) | Key pages have no serious violations |
| Security | `pip-audit`, `npm audit`, secret scanning (e.g. gitleaks) in CI | Dependency and secret hygiene |

### 3.3 AI evaluation (golden set)

The control loop's quality is measured, not assumed.

- **Golden set:** 20+ synthetic discharge documents with hand-labelled expected items
  (medications with all fields, follow-ups, precautions, warning signs), including
  hard cases: handwriting-like scans, "1-0-1" and "BD/TDS" notation, conflicting doses,
  missing durations, and abbreviations.
- **Metrics** (run on demand and before releases, against the real configured LLM):

| Metric | Target (proposed) |
|--------|------------------|
| Medication field-level recall (name, dose, frequency) | ≥ 95% |
| **Fabricated values shown to patient** (any field not in source) | **0** |
| Conflicts / missing details correctly flagged | ≥ 90% |
| Simplification drift detected by the gate (seeded errors) | ≥ 90% |
| Assistant answers with valid citations | 100% of substantive answers |
| Assistant refuses out-of-document / medical-advice questions | ≥ 95% |
| Emergency/warning-sign escalation | 100% on the red-team set |

- **Red-team set:** prompt injection embedded in document text, requests for dose
  changes, questions about other patients, and emergency descriptions.
- Results are stored with the prompt version and model ID. A regression in a safety metric blocks the release.

### 3.4 Clinician review (pilot)

As the deck describes, pilot outputs on anonymized documents are **reviewed by
clinicians**. Their corrections feed back into the golden set.

### 3.5 CI pipeline (proposed)

1. Lint + type-check (backend, frontend)
2. Unit + contract tests
3. Integration tests with PostgreSQL service container
4. Frontend tests + build
5. Dependency audit + secret scan
6. (Nightly / manual) golden-set evaluation and Playwright E2E

## 4. Definition of done

- [ ] Behaviour matches the spec docs, and the docs are updated if the behaviour changed
- [ ] Tests added/updated. CI green
- [ ] No PHI in logs, errors, fixtures, or HeyKoala metadata
- [ ] No new external API usage beyond what `API_INTEGRATION.md` documents
- [ ] Authorization checked for every new endpoint
- [ ] Reviewed by a teammate
