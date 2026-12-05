# API Integration — Discharge Assistant AI

This file covers:

- **Part A:** the external **HeyKoala voice API**, documented **only** from the two
  provided guides:
  - `HeyKoala_API_Integration_Guide (3).pdf` (called **[HK]** below). This is the more recent
    and more detailed guide, so treat it as primary.
  - `Web Call API — Integration Guide (1).pdf` (called **[WC]** below).
- **Part B:** how Discharge Assistant AI uses it.
- **Part C:** the *proposed* internal REST API of our own FastAPI backend.

> ⚠️ Do not add HeyKoala endpoints, fields, or behaviours that are not in these guides.
> Where the guides are silent, this file says **"Not documented"**.

---

# Part A — HeyKoala API reference (from the guides)

## A1. How it works [WC]

1. **Our backend** calls `POST /webCall` with our API key in the `X-API-Key` header.
2. It gets back a `token` and a `room_name`. Our app joins the call with that token
   through the client SDK.
3. The agent joins and **POSTs to our `webhook_url`** to ask how to behave. Our webhook
   returns the agent config.

## A2. Web Call API: `POST https://worker.heykoala.ai/webCall` [HK]

Gets the **agent room token** used to join the agent room with the client SDK.

**Headers**

| Header | Value |
|--------|-------|
| `accept` | `*/*` |
| `X-API-Key` | `<your-api-key>` (server-side secret) |
| `Content-Type` | `application/json` |

**Request body**

```json
{
  "participant_name": "user",
  "participant_identity": "user123",
  "webhook_url": "https://your-server.com/webhook",
  "metadata": { "key": "value" },
  "noise_cancellation": true,
  "noise_cancellation_provider": "krisp_viva",
  "noise_cancellation_level": 75
}
```

| Field | Required [WC] | Meaning |
|-------|:-:|---------|
| `participant_name` | yes | The user's display name in the call |
| `participant_identity` | yes | Unique ID for the user |
| `webhook_url` | yes | Our URL that the agent calls to get its config (STT, LLM, TTS, prompt, tools, …) |
| `metadata` | no | Extra data about this call. Passed as-is to our webhook |
| `noise_cancellation` | no | `true` removes background noise from the user's mic. Default `false` [WC] |
| `noise_cancellation_provider` | no | `krisp` (default, background noise), `krisp_viva` (also removes nearby voices), or `hush` [WC] |
| `noise_cancellation_level` | no | 0–100. Used only by `krisp_viva` and `hush` [WC] |

[HK] says to use the three noise-cancellation fields "as shown":
`true` / `"krisp_viva"` / `75`. **Our default follows [HK].**

**Response**

```json
{
  "token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
  "room_name": "webcall-heykoala-f7757a67",
  "agent_name": "AD_NdRxhxN99KZj",
  "participant_identity": "user123",
  "participant_name": "user"
}
```

- `token`: used by the client SDK to join the call.
- `room_name`: the call's ID. [WC] says to "keep it to fetch the recording later".
  **The recording API is not documented. Do not implement recording fetch.**
- `agent_name`: the agent's identifier.

Error responses and status codes: **Not documented.** Treat any non-2xx response as a
failure. Log the status code (not the body) and show a friendly "voice assistant
unavailable" message.

## A3. Agent-config webhook (our `webhook_url`)

**Request from HeyKoala to us [WC]:** `POST` with body:

```json
{"room_name": "webcall-heykoala-a1b2c3d4", "phone_number": "unknown", "metadata": {"customer_id": "CUST-789"}}
```

**We must reply within 10 seconds** with a JSON config [WC]. To **refuse the call**,
return `{"allow": false}` [WC].

**Response fields [HK]**

```jsonc
{
  "system_prompt": "agent prompt",
  "model_type": "standard",            // fixed
  "first_message": "",                 // greeting or initial message (optional)
  "uninterruptible_greeting": false,   // if true, user can't interrupt the greeting (optional)
  "stt_config": {},                    // see A4
  "llm_config": {},                    // see A5
  "tts_config": {},                    // see A6
  "tools": [],                         // see A7 (optional)
  "mcp_servers": "",                   // MCP URL (optional)
  "vad_config": {},                    // see A8
  "call_event_webhook": {}             // see A9 (optional)
}
```

**Additional response fields [WC]** ("every field is optional" per [WC]):

| Field | Meaning | Default [WC] |
|-------|---------|--------------|
| `system_prompt` | Agent instructions: who it is, what to do, how to talk | — |
| `first_message` | Greeting said word for word. If empty, the agent writes its own | — |
| `stt_config` | Speech-to-text service | AssemblyAI |
| `llm_config` | Model that thinks and replies | OpenAI `gpt-4.1-mini` |
| `tts_config` | Text-to-speech service | Cartesia |
| `tools` | Our APIs the agent can call | — |
| `thinking_sound` | Soft typing sound while the agent works | `true` |
| `background_sound` | Light office ambience | `true` |
| `max_call_duration` | Max call length, seconds | `480` |
| `max_silence_seconds` | End call after this long with no speech | `60` |
| `inactivity_timeout` + `inactivity_message` | After N silent seconds, say the message | — |
| `transfer_numbers` | Human teams the agent can transfer to, e.g. `{"sales": "+911234567890"}` | — |
| `call_event_webhook` | Our URL for call updates | — |
| `metadata` | Extra data sent back to us in call updates | — |

**Example webhook response [WC]**

```json
{
  "system_prompt": "You are Maya, a friendly support agent for Acme. Keep answers short. When the issue is solved, say goodbye and end the call.",
  "first_message": "Hi, this is Maya from Acme. How can I help you today?",
  "thinking_sound": true,
  "background_sound": false,
  "max_call_duration": 600,
  "tools": [ { "name": "get_order_status", "...": "as above" } ],
  "call_event_webhook": {"webhook_url": "https://api.example.com/voice/events"}
}
```

Model config format (same shape for `stt_config`, `llm_config`, `tts_config`) [WC]:
`{"provider": "<provider>", "config": {"model": "<model>", ...}}`

## A4. STT config [HK]

**Option 1: Sarvam**
```json
"stt_config": { "provider": "sarvam", "config": { "model": "saaras:v3", "language": "en-IN" } }
```
`language`: `"en-IN"`, or `"unknown"` to detect more than one language.

**Option 2: Deepgram**
```json
"stt_config": { "provider": "inference", "config": { "model": "deepgram/nova-3", "language": "en" } }
```

## A5. LLM config [HK]

**Option 1: GPT-5.4 Mini**
```json
"llm_config": { "provider": "inference", "config": { "model": "openai/gpt-5.4-mini", "temperature": 0.4 } }
```
**Option 2: Gemini Flash Lite**
```json
"llm_config": { "provider": "inference", "config": { "model": "gemini-3.1-flash-lite", "temperature": 0.4 } }
```
[WC] also shows `{"provider": "openai", "config": {"model": "gpt-4.1-mini", "temperature": 0.3}}`
as a format example. **We use the [HK] `inference` options.**

## A6. TTS config [HK]

**Option 1: Cartesia**
```json
"tts_config": { "provider": "inference", "config": { "model": "cartesia/sonic-3", "voice": "95d51f79-c397-46f9-b49a-23763d3eaa2d", "language": "en" } }
```
**Option 2: Sarvam**
```json
"tts_config": { "provider": "sarvam", "config": { "model": "bulbul:v3", "target_language_code": "en-IN", "speaker": "shubh" } }
```

## A7. Tools [HK][WC]

A tool tells the agent "you can call this API". The agent decides when to use it from
the `description`, fills in the `parameters`, calls the API, and uses the answer in its reply [WC].

**Tool fields**

| Field | Required | Notes |
|-------|:-:|-------|
| `name` | yes | Function name the LLM sees |
| `description` | yes | Tells the LLM when to call it. Make it specific |
| `method` | yes | `GET`, `POST`, `PUT`, `PATCH`, `DELETE` |
| `url` | yes | May contain `{placeholders}`, filled from parameters with the same name |
| `headers` | no | Static headers sent on every request, e.g. an API key |
| `parameters` | no | List of arguments the LLM fills in |

**Parameter fields**

| Field | Notes |
|-------|-------|
| `name` | Argument name |
| `type` | `string`, `number`, `integer`, `boolean`, `array`, `object` |
| `description` | Tells the LLM what to fill in |
| `required` | `true` / `false`, default `false` |
| `enum` | Optional list of allowed values |
| `location` | `query`, `body`, `header` or `path`. Default `body` |

**GET example [HK]**
```json
{
  "name": "get_order_status",
  "description": "Look up the current status of a customer's order. Call this when the caller asks where their order is.",
  "method": "GET",
  "url": "https://api.example.com/orders/{order_id}",
  "headers": { "Authorization": "Bearer <your-api-token>" },
  "parameters": [
    { "name": "order_id", "type": "string", "description": "The order number the caller gives, e.g. 6681", "required": true, "location": "path" },
    { "name": "include_items", "type": "boolean", "description": "Whether to include the list of items in the order", "location": "query" }
  ]
}
```

**POST example [HK]**
```json
{
  "name": "book_appointment",
  "description": "Book an appointment once the caller has confirmed the date, time and their name.",
  "method": "POST",
  "url": "https://api.example.com/appointments",
  "headers": { "x-api-key": "<your-api-key>" },
  "parameters": [
    { "name": "customer_name", "type": "string", "description": "Caller's full name", "required": true },
    { "name": "date", "type": "string", "description": "Date in YYYY-MM-DD format", "required": true },
    { "name": "time_slot", "type": "string", "description": "Chosen slot", "required": true, "enum": ["morning", "afternoon", "evening"] },
    { "name": "notes", "type": "string", "description": "Anything else the caller mentioned" }
  ]
}
```

The response format the agent expects from a tool API is **not documented**. The agent
"uses the answer in its reply" [WC]. Return small, plain JSON.

## A8. VAD config [HK]

| Field | Default | Meaning |
|-------|---------|---------|
| `min_silence_duration` | 0.55 s | Silence before VAD says the caller stopped (end of turn, not interruption) |
| `activation_threshold` | 0.5 | Confidence (0–1) needed to count audio as speech. Raise to 0.6–0.7 if the agent's own voice echoes back and triggers it |
| `min_speech_duration` | 0.05 s | Shortest sound burst counted as speech |
| `prefix_padding_duration` | 0.5 s | Audio kept from just before speech so the first syllable isn't clipped |
| `min_endpointing_delay` | 0.3 s | Shortest wait before the agent replies when the turn detector is sure the caller is done |
| `max_endpointing_delay` | 1.5 s | Longest wait when the turn detector thinks the caller isn't finished |
| `min_interruption_duration` | 0.5 s | How long the caller must speak to cut the agent off |
| `min_interruption_words` | 0 | Keep at 0. Higher adds STT delay and ignores one-word interrupts like "stop" |
| `resume_false_interruption` | true | If an interruption was noise, the agent carries on |
| `false_interruption_timeout` | 0.9 s | Time before a no-speech interruption counts as false |

```json
"vad_config": {
  "min_silence_duration": 0.55, "activation_threshold": 0.5, "min_speech_duration": 0.05,
  "prefix_padding_duration": 0.5, "min_endpointing_delay": 0.3, "max_endpointing_delay": 1.5,
  "min_interruption_duration": 0.5, "min_interruption_words": 0,
  "resume_false_interruption": true, "false_interruption_timeout": 0.9
}
```

## A9. Call events [HK]

```jsonc
"call_event_webhook": {
  "webhook_url": "https://example.com",   // must be a POST endpoint; call events are sent here
  "call_events": ["room_started", "room_finished", "participant_joined", "participant_left"]
}
```
[WC] describes call updates as including "when the call ends and how long it lasted".
**The event payload schema is not documented.** Store payloads raw (`voice_call_events.payload`)
and parse defensively.

## A10. Client SDK [HK]

```bash
npm install @heykoalaai/client
```
```js
import { HeyKoalaCall } from '@heykoalaai/client';

const call = new HeyKoalaCall();
call.on('status', (status) => console.log(status));   // connecting → listening / thinking / speaking → ended
call.on('transcript', (t) => console.log(t.speaker, t.text, t.final));
call.on('error', (err) => console.error(err.code, err.message));

await call.start({ token });   // token from POST /webCall
await call.toggleMute();
await call.end();
```
[WC] mentions the "LiveKit client SDK". **We use `@heykoalaai/client` as documented in [HK].**

## A11. Known differences between the two guides

| Topic | [HK] | [WC] | Our choice |
|-------|------|------|-----------|
| Client SDK | `@heykoalaai/client` | LiveKit client SDK | `@heykoalaai/client` |
| Noise cancellation | `true`, `krisp_viva`, `75` "use as shown" | default `false`, `krisp` | [HK] values |
| `model_type` | `"standard"` (fixed) | not mentioned | send `"standard"` |
| LLM config example | `inference` + `openai/gpt-5.4-mini` / `gemini-3.1-flash-lite` | `openai` + `gpt-4.1-mini` | [HK] |
| Extra fields (`thinking_sound`, `max_call_duration`, …) | not mentioned | documented | use where useful |
| `uninterruptible_greeting`, `mcp_servers`, `vad_config` | documented | not mentioned | use `vad_config`; others optional |

If behaviour differs from either guide during integration, record it here.

---

# Part B — How Discharge Assistant AI uses HeyKoala

## B1. Purpose

Voice is a channel for the **Patient Assistance Agent** (ARCHITECTURE §4.4). Patients
can ask "When do I take my tablets?" or "When is my follow-up?" and hear answers taken
from their **verified** discharge content. Sarvam STT/TTS with `en-IN` (or `unknown` for
mixed-language speech) supports the deck's multilingual future scope.

## B2. Sequence

```
Patient (browser)          Our backend                        HeyKoala
     │ POST /api/v1/voice/calls  │                                 │
     │ (JWT, document_id) ──────►│ check ownership, consent,       │
     │                           │ document status                 │
     │                           │ create voice_calls row,         │
     │                           │ per-call webhook secret         │
     │                           │ POST /webCall (X-API-Key) ─────►│
     │                           │◄──── token, room_name, agent_name
     │◄──── { token } ───────────│ store room_name                 │
     │ HeyKoalaCall.start({token}) ───────────────────────────────►│
     │                           │◄── POST webhook_url {room_name, │
     │                           │     phone_number, metadata}     │
     │                           │ validate secret + room_name     │
     │                           │ build config from DB (<10 s)    │
     │                           │──── config JSON ───────────────►│
     │◄═════════════ voice conversation ══════════════════════════►│
     │                           │◄── tool call (Bearer tool token)│
     │                           │──── verified items JSON ───────►│
     │                           │◄── call events (POST)           │
     │ call.end()                │ mark ended, revoke tool token   │
```

## B3. `/webCall` request we send

```json
{
  "participant_name": "<patient first name or 'Patient'>",
  "participant_identity": "<opaque voice participant id>",
  "webhook_url": "<PUBLIC_BASE_URL>/api/v1/voice/config/<voice_call_id>?k=<per-call secret>",
  "metadata": { "voice_call_id": "<uuid>" },
  "noise_cancellation": true,
  "noise_cancellation_provider": "krisp_viva",
  "noise_cancellation_level": 75
}
```
**No PHI in `metadata`.** It is echoed back to our webhook and possibly stored by the provider.

## B4. Config webhook response we return

Built by `backend/app/voice/config_builder.py` **from precomputed data only**. No OCR
or document-LLM calls, because of the 10-second limit.

```jsonc
{
  "system_prompt": "<versioned voice prompt; see B5>",
  "model_type": "standard",
  "first_message": "Hello, I'm your discharge assistant. I can explain your discharge instructions. I don't replace your doctor. What would you like to know?",
  "uninterruptible_greeting": true,       // ensures the disclaimer is heard
  "stt_config": { "provider": "sarvam", "config": { "model": "saaras:v3", "language": "en-IN" } },
  "llm_config": { "provider": "inference", "config": { "model": "openai/gpt-5.4-mini", "temperature": 0.4 } },
  "tts_config": { "provider": "sarvam", "config": { "model": "bulbul:v3", "target_language_code": "en-IN", "speaker": "shubh" } },
  "vad_config": { /* A8 defaults */ },
  "tools": [ /* B6 */ ],
  "max_call_duration": 480,
  "max_silence_seconds": 60,
  "inactivity_timeout": 20,
  "inactivity_message": "Are you still there?",
  "thinking_sound": true,
  "background_sound": false,
  "call_event_webhook": {
    "webhook_url": "<PUBLIC_BASE_URL>/api/v1/voice/events/<voice_call_id>?k=<per-call secret>",
    "call_events": ["room_started", "room_finished", "participant_joined", "participant_left"]
  }
}
```
Provider and model choices are set through environment variables (see `SETUP.md`), and only
the options listed in A4–A6 are used. Refuse with `{"allow": false}` if validation fails.
`transfer_numbers` is **not** used in the MVP, because web calls have no telephony
handoff design yet.

## B5. Voice system prompt requirements

The prompt (versioned in `backend/app/voice/prompts/`) must tell the agent to:
1. Explain only the patient's discharge document, using the tools. Never answer from general knowledge.
2. Use short, simple sentences. Repeat medication names and times clearly.
3. Never diagnose, change doses, or give new advice. Say "Please ask your doctor" instead.
4. If the patient mentions a warning sign or emergency symptoms, tell them to contact
   their doctor or local emergency services right away.
5. For items the tools report as `unclear`, say the detail is unclear in the document
   and should be confirmed with the care team.
6. Not read out identifiers (record numbers, etc.).

## B6. Tools we expose to the voice agent *(proposed)*

All tools are **read-only `GET`s** on our backend. Each carries the per-call tool token
in a static header. They take no patient or document IDs, because the scope comes from the token.

```json
[
  {
    "name": "get_medication_schedule",
    "description": "Get the patient's verified medicine schedule from their discharge document. Call this when the patient asks which medicines to take, when, or how.",
    "method": "GET",
    "url": "<PUBLIC_BASE_URL>/api/v1/voice/tools/medications",
    "headers": { "Authorization": "Bearer <per-call tool token>" },
    "parameters": [
      { "name": "time_slot", "type": "string", "description": "Optional part of day the patient asks about", "enum": ["morning", "afternoon", "evening", "night"], "location": "query" }
    ]
  },
  {
    "name": "get_follow_ups",
    "description": "Get the patient's verified follow-up appointments and tests. Call this when the patient asks when to come back or see the doctor.",
    "method": "GET",
    "url": "<PUBLIC_BASE_URL>/api/v1/voice/tools/follow-ups",
    "headers": { "Authorization": "Bearer <per-call tool token>" }
  },
  {
    "name": "get_precautions_and_warning_signs",
    "description": "Get verified precautions, diet and activity instructions, and warning signs that need medical attention. Call this when the patient asks what to avoid, what to eat, or what symptoms are dangerous.",
    "method": "GET",
    "url": "<PUBLIC_BASE_URL>/api/v1/voice/tools/instructions",
    "headers": { "Authorization": "Bearer <per-call tool token>" },
    "parameters": [
      { "name": "category", "type": "string", "description": "Which kind of instruction", "enum": ["precaution", "warning_sign", "diet", "activity"], "location": "query" }
    ]
  },
  {
    "name": "get_discharge_summary",
    "description": "Get the plain-language explanation of why the patient was in hospital. Call this when the patient asks about their condition or stay.",
    "method": "GET",
    "url": "<PUBLIC_BASE_URL>/api/v1/voice/tools/summary",
    "headers": { "Authorization": "Bearer <per-call tool token>" }
  }
]
```

Tool response shape (ours, kept small for speech):
```json
{ "items": [ { "text": "Paracetamol 500 mg, 1 tablet after food, morning and night, for 5 days.", "status": "verified" } ],
  "unclear": [ "The duration for one medicine is unclear in your document." ] }
```

## B7. Frontend voice usage

`frontend/src/features/voice/` wraps `HeyKoalaCall`:
- Requests `{ token }` from our backend. It never calls `/webCall` directly.
- Maps `status` events (`connecting` → `listening` / `thinking` / `speaking` → `ended`) to UI states.
- Shows the live transcript from `transcript` events (`t.speaker`, `t.text`, `t.final`).
  Final segments are sent to the backend **only** if the patient granted `transcript_storage` consent.
- Handles `error` (`err.code`, `err.message`) with a friendly fallback to text chat.
- Mute through `toggleMute()`, hang up through `end()`.

---

# Part C — Internal REST API *(proposed)*

Base path `/api/v1`. JSON. Auth is a JWT bearer token unless noted. These are **our own** endpoints, to be
built in the roadmap phases. They will be finalized as an OpenAPI schema generated by FastAPI.

| Area | Method & path | Who | Purpose |
|------|---------------|-----|---------|
| Auth | `POST /auth/register` · `POST /auth/login` · `POST /auth/refresh` · `POST /auth/logout` · `POST /auth/verify-email` · `POST /auth/mfa/enroll` · `POST /auth/mfa/verify` | public / any | Account lifecycle |
| Hospitals | `POST /hospitals` · `GET /hospitals/{id}` · `POST /hospitals/{id}/verification` | hospital_admin | Register + submit verification docs |
| Doctors | `POST /hospitals/{id}/invitations` · `POST /doctors/me/verification` · `POST /hospitals/{id}/doctors/{uid}/attest` | hospital_admin / doctor | Invite, submit licence, attest affiliation |
| Admin | `GET /admin/verifications` · `POST /admin/verifications/{id}/decision` | platform_admin | Verification queue |
| Documents | `POST /documents` (multipart) · `GET /documents` · `GET /documents/{id}` · `GET /documents/{id}/status` · `DELETE /documents/{id}` · `GET /documents/{id}/pages/{n}/image` | owner / hospital doctor | Upload + status + source view |
| Review | `GET /review/queue` · `GET /documents/{id}/flags` · `POST /flags/{id}/resolve` · `POST /documents/{id}/approve` | verified doctor | Professional review |
| Dashboard | `GET /documents/{id}/plan` | patient | Recovery plan (items, schedule, follow-ups, warning signs, unclear) |
| Chat | `POST /documents/{id}/chat` | patient | Text Patient Assistance Agent |
| Notifications | `POST /push/subscriptions` · `DELETE /push/subscriptions/{id}` · `POST /reminders/{id}/ack` | patient | Web Push |
| Voice | `POST /voice/calls` · `POST /voice/calls/{id}/end` · `POST /voice/calls/{id}/transcript` | patient | Start/end call, optional transcript |
| Voice webhooks | `POST /voice/config/{voice_call_id}?k=` · `POST /voice/events/{voice_call_id}?k=` | HeyKoala (per-call secret) | Agent config, call events |
| Voice tools | `GET /voice/tools/medications` · `/follow-ups` · `/instructions` · `/summary` | HeyKoala (per-call tool token) | Read-only verified data |
| Health | `GET /healthz` | public | Liveness |

Error format (proposed): `{"error": {"code": "string", "message": "human readable"}}`. No PHI in errors.
