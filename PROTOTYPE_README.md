# Discharge Assistant — Team Zerotrace (ForgeX 2026)

Turn confusing, jargon-heavy hospital discharge summaries into a simple, structured patient care plan and let patients speak with a real-time Voice AI assistant (**Hey Koala**) grounded strictly in their discharge summary, powered by **AWS Bedrock (via OpenRouter)**.

---

## Key Features

- **1-Click Sample & PDF/TXT Upload**: Upload a hospital discharge PDF/TXT, paste text directly, or click **Load Sample Discharge Summary** for a 5-second live demo.
- **Plain-Language Care Plan**: Expands clinical abbreviations (`BD`, `OD`, `TDS`, `HS`, `SOS`, `post-prandial`) into clear schedules with Morning / Afternoon / Night medication badges, Diet & Activity rules, Warning Signs, and Follow-Up details.
- **Real-Time Voice AI (Hey Koala + LiveKit)**: Single-click browser voice call with Krisp noise cancellation, live pulsing waveform visualization, and automatic AI audio playback.
- **Safety Guardrails & Real-Time Red-Flag Alerts**:
  - `ask_care_plan_advisor`: Verifies detailed medicine/diet questions strictly against the patient's discharge summary via AWS Bedrock (`anthropic/claude-haiku-5.5`).
  - `flag_emergency_symptom`: Records urgent red-flag symptoms reported during the call and triggers a flashing **"Urgent Care Alert — Contact Doctor"** banner on the patient dashboard via 2-second live polling.

---

## Project Structure

```text
discharge-assistant/
├── main.py              # Single-server FastAPI backend, OpenRouter/Bedrock & Hey Koala webhooks
├── static/
│   └── index.html       # Responsive Tailwind + Vanilla JS + LiveKit Client frontend
├── requirements.txt     # Python dependencies
├── .env                 # Environment secrets (not committed)
└── README.md
```

---

## Environment Variables (`.env`)

Ensure your `.env` file contains:

```env
OPENROUTER_API_KEY=your_openrouter_api_key
HEYKOALA_API_KEY=your_heykoala_api_key
PUBLIC_BASE_URL=https://your-public-tunnel-url.example
LIVEKIT_URL=wss://your-livekit-instance.livekit.cloud
```

> **Note:** `PUBLIC_BASE_URL` must point to your public HTTPS tunnel URL (e.g., ngrok or Cloudflare Tunnel forwarding port `8000`) so Hey Koala's cloud worker can reach `/api/koala/config`, `/api/koala/events`, `/api/tools/advisor`, and `/api/tools/red-flag`.

---

## Sign-in (DischargeAssistant auth server, Port 8001)

Login, registration, sessions, roles and the user database come from the main **DischargeAssistant** backend; this prototype adds no auth APIs of its own. Start it first:

```powershell
cd ..\DischargeAssistant\backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8001
```

The prototype forwards `/api/v1/auth/*` (plus `/api/v1/meta/demo-accounts` and `/api/v1/doctors/me`) to it same-origin, so no CORS or cookie changes are needed. Optional: `AUTH_SERVER_URL` overrides the default `http://127.0.0.1:8001`.

- **Roles:** patients and doctors only.
- **Patients** see only care plans they created.
- **Doctors** must be verified with an active membership in a verified hospital; they attach each plan to one of those hospitals and can open only plans linked to them.
- Hey Koala webhooks (`/api/koala/*`, `/api/tools/*`) stay unauthenticated so the voice worker can reach them.

## Install & Run (Port 8000)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn main:app --host 0.0.0.0 --port 8000 --reload
```

Then open `http://localhost:8000` (or your `PUBLIC_BASE_URL`) in your browser.
