# Folder Structure — Discharge Assistant AI

Status: **implemented** (Phases 1–5). The tree below matches the code, with the
differences listed after it.

```
DischargeAssistant/
├── CLAUDE.md                     # Main instructions for Claude Code sessions
├── README.md                     # Overview + requirements
├── ARCHITECTURE.md
├── DATABASE_SCHEMA.md
├── FOLDER_STRUCTURE.md
├── SECURITY.md
├── API_INTEGRATION.md
├── SETUP.md
├── CONTRIBUTING.md               # Workflow + testing strategy
├── DEVELOPMENT_ROADMAP.md
├── .env.example                  # Variable names only, no values (Phase 1)
├── .gitignore
├── docker-compose.yml            # PostgreSQL for local dev (Phase 1)
│
├── backend/                      # Python + FastAPI
│   ├── pyproject.toml
│   ├── alembic.ini
│   ├── migrations/               # Alembic revisions (mirror DATABASE_SCHEMA.md)
│   ├── app/
│   │   ├── main.py               # FastAPI app factory, router registration
│   │   ├── core/
│   │   │   ├── config.py         # Settings from environment (pydantic-settings)
│   │   │   ├── security.py       # Password hashing, JWT, token helpers
│   │   │   ├── encryption.py     # Field/file envelope encryption
│   │   │   ├── logging.py        # Structured, PHI-free logging
│   │   │   └── permissions.py    # Role + ownership checks (RBAC)
│   │   ├── db/
│   │   │   ├── session.py
│   │   │   └── models/           # SQLAlchemy models, one module per domain
│   │   ├── schemas/              # Pydantic request/response models
│   │   ├── api/
│   │   │   ├── deps.py           # Auth dependencies (current_user, require_role)
│   │   │   └── routers/
│   │   │       ├── auth.py
│   │   │       ├── hospitals.py      # registration + verification
│   │   │       ├── doctors.py        # registration + verification
│   │   │       ├── admin.py          # platform-admin verification queue
│   │   │       ├── documents.py      # upload, status, items
│   │   │       ├── review.py         # professional review
│   │   │       ├── dashboard.py      # patient recovery plan
│   │   │       ├── chat.py           # text Patient Assistance Agent
│   │   │       ├── notifications.py  # Web Push subscriptions
│   │   │       └── voice.py          # start call, config webhook, tools, events
│   │   ├── services/
│   │   │   ├── storage.py        # Encrypted document storage
│   │   │   ├── reminders.py
│   │   │   ├── push.py           # Web Push sender
│   │   │   └── audit.py
│   │   ├── documents/            # Text extraction layer
│   │   │   ├── pdf_text.py       # PyMuPDF
│   │   │   ├── ocr/
│   │   │   │   ├── base.py       # OCREngine interface
│   │   │   │   ├── tesseract.py
│   │   │   │   └── paddle.py
│   │   │   └── preprocess.py     # page rendering, deskew, etc.
│   │   ├── agents/               # Five-agent control loop
│   │   │   ├── base.py           # Agent interface, LLM client abstraction
│   │   │   ├── contracts.py      # Typed I/O models for every agent
│   │   │   ├── extraction.py
│   │   │   ├── organization.py
│   │   │   ├── simplification.py
│   │   │   ├── verification.py   # deterministic checks + LLM cross-check
│   │   │   ├── patient_assistance.py
│   │   │   ├── frequency_map.py  # documented "BD"/"1-0-1" → time-slot rules
│   │   │   └── prompts/          # Versioned prompt files (e.g. extraction.v1.md)
│   │   ├── pipeline/
│   │   │   ├── orchestrator.py   # Stage transitions + document status machine
│   │   │   └── worker.py         # Polls pipeline_jobs (SKIP LOCKED)
│   │   └── voice/                # HeyKoala integration
│   │       ├── client.py         # POST /webCall (server-side, X-API-Key)
│   │       ├── config_builder.py # Builds agent-config webhook response
│   │       ├── tools.py          # Tool definitions served to the agent
│   │       └── prompts/          # Voice system prompt(s), versioned
│   └── tests/
│       ├── conftest.py
│       ├── unit/
│       ├── integration/
│       ├── contract/             # HeyKoala request/response shape tests
│       ├── agents/               # Golden-set evaluations
│       └── fixtures/
│           └── documents/        # ANONYMIZED / SYNTHETIC discharge docs only
│
└── frontend/                     # React + Tailwind CSS
    ├── package.json
    ├── tailwind.config.js
    ├── public/
    │   └── service-worker.js     # Web Push handling
    └── src/
        ├── main.tsx
        ├── app/                  # Routing, providers, layout
        ├── api/                  # Typed client for the backend API
        ├── auth/                 # Login, session refresh, route guards
        ├── features/
        │   ├── upload/
        │   ├── dashboard/        # Medicines today, follow-ups, precautions, warning signs
        │   ├── assistant/        # Text chat
        │   ├── voice/            # @heykoalaai/client wrapper (HeyKoalaCall)
        │   ├── review/           # Doctor review: source highlight + item editor
        │   ├── hospital/         # Hospital admin console
        │   └── admin/            # Platform admin verification queue
        ├── components/           # Shared UI components
        ├── hooks/
        ├── lib/
        └── tests/
```

### Implemented deviations from the tree above

| Planned | Implemented as | Why |
|---|---|---|
| `frontend/src/features/landing/` | `LandingPage`, `LoginPage`, `RegisterPage` | Public marketing + auth screens |
| `backend/app/db/models/` (package) | `backend/app/db/models.py` (single module) | One place to see the whole schema |
| `backend/app/api/routers/hospitals.py`, `doctors.py` | `hospitals.py` holds both; `hospital_data.py` holds hospital-admin document views | Fewer files, same boundaries |
| `backend/migrations/` | `migrations/` + `alembic.ini`; dev boot uses `create_all` | SQLite dev default; Alembic for PostgreSQL |
| `frontend/public/service-worker.js` | present | Web Push handling |
| — | `scripts/dev.py`, `Makefile`, `backend/README.md` | One-command environment |

## Placement rules

| If you are writing… | Put it in… |
|---|---|
| A new HTTP endpoint | `backend/app/api/routers/<domain>.py` + schemas in `backend/app/schemas/` |
| Business logic | `backend/app/services/` (routers stay thin) |
| Anything that calls an LLM for the document pipeline | `backend/app/agents/` |
| Anything that calls HeyKoala | `backend/app/voice/` (backend) or `frontend/src/features/voice/` (client SDK only) |
| A prompt | A versioned file in `prompts/`. Never inline long prompts in code |
| A DB change | Alembic migration **and** `DATABASE_SCHEMA.md` |
| Test documents | `backend/tests/fixtures/documents/`, anonymized/synthetic only |

## Naming

- Python: `snake_case` modules and functions, `PascalCase` classes.
- TypeScript/React: `PascalCase.tsx` components, `camelCase.ts` utilities.
- Prompt files: `<agent>.v<N>.md`. Bumping the version is required whenever behaviour changes.
