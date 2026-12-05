# Environment Setup — Discharge Assistant AI

> **Status:** the code exists and these commands work. SQLite is the zero-config dev
> default; PostgreSQL is optional via `docker compose`. Commands below were verified on
> Linux with Python 3.11+ and Node 20+. Windows uses `.venv/Scripts/activate`.

---

## 1. Prerequisites

| Tool | Version (proposed) | Used for |
|------|-------------------|----------|
| Git | any recent | Source control |
| Python | 3.12 | FastAPI backend, agents, OCR wrappers |
| Node.js | 20 LTS or later | React + Tailwind frontend, `@heykoalaai/client` |
| PostgreSQL | 16 (via Docker or local install) | Primary database |
| Docker + Docker Compose | recent | Local PostgreSQL (optional but recommended) |
| Tesseract OCR | 5.x | If `OCR_ENGINE=tesseract` (needs the `eng` language data) |
| PaddleOCR | per its install guide | If `OCR_ENGINE=paddleocr` |
| A public HTTPS tunnel | any | HeyKoala must reach our webhook and tool URLs during local voice testing |

Windows note: install Tesseract and add its install directory to `PATH`, or set
`TESSERACT_CMD` to the full path of `tesseract.exe`.

## 2. External services and credentials

| Service | Needed from phase | What you need | Where it goes |
|---------|-------------------|---------------|---------------|
| HeyKoala | Phase 5 (voice) | API key (sent as `X-API-Key`) | `HEYKOALA_API_KEY` |
| Document-pipeline LLM | Phase 3 | Provider API key. **Provider is an open decision** | `LLM_PROVIDER`, `LLM_MODEL`, `LLM_API_KEY` |
| Web Push | Phase 4 | VAPID key pair (generate locally) | `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY`, `VAPID_SUBJECT` |
| Email (verification, invites) | Phase 2 | SMTP or provider credentials. **Provider is an open decision** | `SMTP_*` |

Get credentials from the team's secret holder. **Never commit them, paste them into docs,
or share them in chat.**

## 3. Environment variables

`.env.example` (to be created in Phase 1) lists every variable **without values**. Copy
it to `.env` locally. `.env` is git-ignored.

### Core
| Variable | Example / format | Notes |
|----------|------------------|-------|
| `APP_ENV` | `development` \| `test` \| `production` | |
| `PUBLIC_BASE_URL` | `https://<your-tunnel-or-domain>` | Public backend URL. Used to build HeyKoala `webhook_url`, tool URLs, and event URLs |
| `FRONTEND_ORIGIN` | `http://localhost:5173` | CORS allow-list |
| `DATABASE_URL` | `postgresql+psycopg://<user>:<password>@localhost:5432/discharge_assistant` | |
| `JWT_SECRET` | random ≥ 32 bytes | |
| `DATA_ENCRYPTION_KEY` | base64 32-byte key | Envelope key for PHI files and columns |
| `DOCUMENT_STORAGE_DIR` | `./var/documents` | Local encrypted storage (dev). Production backend is an open decision |
| `MAX_UPLOAD_MB` | `20` | |
| `MAX_PAGES` | `30` | |

### OCR / documents
| Variable | Example | Notes |
|----------|---------|-------|
| `OCR_ENGINE` | `tesseract` \| `paddleocr` | |
| `TESSERACT_CMD` | path to binary | optional |
| `OCR_LANGS` | `eng` | |
| `OCR_MIN_CONFIDENCE` | `0.80` | Spans below this become `low_ocr_confidence` flags |

### Document-pipeline LLM
| Variable | Notes |
|----------|-------|
| `LLM_PROVIDER` | Open decision |
| `LLM_MODEL` | Open decision |
| `LLM_API_KEY` | secret |
| `LLM_TIMEOUT_SECONDS` | e.g. `60` |

### HeyKoala voice (values from `API_INTEGRATION.md` Part A)
| Variable | Default | Notes |
|----------|---------|-------|
| `HEYKOALA_API_KEY` | — | secret, backend only |
| `HEYKOALA_BASE_URL` | `https://worker.heykoala.ai` | `/webCall` is appended |
| `VOICE_STT_PROVIDER` | `sarvam` | `sarvam` (`saaras:v3`) or `inference` (`deepgram/nova-3`) |
| `VOICE_STT_LANGUAGE` | `en-IN` | `en-IN` or `unknown` (Sarvam). `en` (Deepgram) |
| `VOICE_LLM_MODEL` | `openai/gpt-5.4-mini` | or `gemini-3.1-flash-lite` |
| `VOICE_LLM_TEMPERATURE` | `0.4` | |
| `VOICE_TTS_PROVIDER` | `sarvam` | `sarvam` (`bulbul:v3`, speaker `shubh`) or `inference` (`cartesia/sonic-3`) |
| `VOICE_MAX_CALL_SECONDS` | `480` | `max_call_duration` |
| `VOICE_MAX_SILENCE_SECONDS` | `60` | `max_silence_seconds` |

### Web Push and email
`VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY`, `VAPID_SUBJECT` (`mailto:` contact),
`SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `EMAIL_FROM`.

### Frontend (`frontend/.env`)
| Variable | Notes |
|----------|-------|
| `VITE_API_BASE_URL` | e.g. `http://localhost:8000/api/v1` |
| `VITE_VAPID_PUBLIC_KEY` | public key only |

The frontend **never** receives `HEYKOALA_API_KEY`, `LLM_API_KEY`, or any other secret.

## 4. Local setup

### Fast path (single command)

```bash
cd backend && python3 -m venv .venv && . .venv/bin/activate && pip install -e ".[dev]" && cd ..
cd frontend && npm install && cd ..
cp .env.example .env
make dev            # or: python3 scripts/dev.py
```

`scripts/dev.py` starts the API on `:8000`, waits for `/api/v1/healthz`, then starts Vite
on `:5180` (proxy `/api` → `:8000`). It seeds synthetic demo data and prints the demo
logins, which also appear on the sign-in page. Open **http://localhost:5180**.

### Manual path

```bash
# 0. Optional: PostgreSQL instead of SQLite
docker compose up -d postgres
# set DATABASE_URL=postgresql+psycopg://discharge:discharge@localhost:5432/discharge
# and pip install -e "backend[psycopg]", then `cd backend && alembic upgrade head`

# 1. Backend (tables are created automatically on boot; synthetic demo seeded in development)
cd backend
. .venv/bin/activate
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

# 2. Pipeline worker (optional — uploads also process in a background thread in dev)
python -m app.pipeline.worker

# 3. Frontend
cd frontend
npm run dev
```

Verify: `GET http://localhost:8000/api/v1/healthz` returns OK, the FastAPI docs open at
`http://localhost:8000/docs`, and the web app at `http://localhost:5180`.

### Demo accounts (development seed)

| Role | Email | Password |
|------|-------|----------|
| Patient | `patient@demo.dischargeassistant.app` | `DemoClinic2026!` |
| Doctor | `doctor@demo.dischargeassistant.app` | `DemoClinic2026!` |
| Hospital admin | `hospital@demo.dischargeassistant.app` | `DemoClinic2026!` |
| Platform admin | `platform@demo.dischargeassistant.app` | `DemoClinic2026!` |

The patient account comes with one synthetic discharge PDF that has already been through
the pipeline: most items are verified and one is flagged for doctor review, so the full
"flag → review → publish" demo path works out of the box.

### Scripts

| Command | What it does |
|---------|--------------|
| `make dev` / `python3 scripts/dev.py` | Backend + frontend with health checks |
| `make backend` / `make frontend` | One side only |
| `make worker` | Polling pipeline worker |
| `make test` | `pytest` + `vitest` |
| `make lint` | `ruff check` + `tsc --noEmit` |
| `make migrate` | Alembic upgrade (PostgreSQL) |
| `make seed` | Idempotent synthetic demo seed |

## 5. Local voice testing

HeyKoala calls our backend, so the backend must be reachable over public HTTPS:
1. Start a tunnel to `localhost:8000` and set `PUBLIC_BASE_URL` to the tunnel URL.
2. Make sure `HEYKOALA_API_KEY` is set.
3. Log in as a seeded test patient with a `published` **synthetic** document and click
   "Talk to assistant".
4. Check the backend logs: `/webCall` succeeded, the config webhook answered in under 10 s,
   and tool calls were authorized.

Use only synthetic data over tunnels.

## 6. Seed data (Phase 1+)

A seed script will create one user for each role, one verified hospital, one verified doctor, and
a few **synthetic** discharge documents from `backend/tests/fixtures/documents/`.

## 7. Running tests

See `CONTRIBUTING.md` → Testing strategy. Target commands:
```bash
cd backend && pytest
cd frontend && npm test
```

## 8. Troubleshooting

| Symptom | Likely cause |
|---------|--------------|
| OCR returns empty text | Tesseract not on `PATH` / `TESSERACT_CMD` wrong / language data missing |
| HeyKoala agent joins but behaves generically | Config webhook not reachable, too slow (>10 s), or returning invalid JSON |
| Call refused right away | Our webhook returned `{"allow": false}`: secret/room mismatch or stale call |
| Push notifications never arrive | VAPID keys mismatch between backend and frontend, or the service worker is not registered |
