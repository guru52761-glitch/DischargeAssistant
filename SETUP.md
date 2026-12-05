# Environment Setup — Discharge Assistant AI

> **Status:** no application code exists yet, so none of the commands below can run
> today. This file defines the target environment. Phase 1 of the roadmap creates the
> files it refers to (`.env.example`, `docker-compose.yml`, `backend/pyproject.toml`,
> `frontend/package.json`). Once they exist, update this file with the exact commands.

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

## 4. Local setup (target procedure, once Phase 1 exists)

```bash
# 1. Database
docker compose up -d postgres

# 2. Backend
cd backend
python -m venv .venv
source .venv/Scripts/activate      # Windows Git Bash; use .venv/bin/activate on macOS/Linux
pip install -e ".[dev]"
cp ../.env.example ../.env         # then fill in values
alembic upgrade head
uvicorn app.main:app --reload --port 8000

# 3. Pipeline worker (separate terminal)
python -m app.pipeline.worker

# 4. Frontend (separate terminal)
cd frontend
npm install
npm run dev                        # http://localhost:5173
```

Verify: `GET http://localhost:8000/api/v1/healthz` returns OK, and the FastAPI docs open at
`http://localhost:8000/docs`.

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
