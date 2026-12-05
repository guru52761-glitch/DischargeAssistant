# Architecture — Discharge Assistant AI

> Every layer moves information forward while keeping the output connected to the
> uploaded document.

Status: **design**. Items marked *(proposed)* are design decisions made for this
documentation. They are not taken from the source deck or API guides and can be changed.

---

## 1. Layered system view (from the project deck)

```
┌──────────────┐  ┌────────────────────┐  ┌──────────┐  ┌──────────────────┐  ┌───────────────┐  ┌──────────────────────┐
│ User         │→ │ Document           │→ │ Backend  │→ │ AI processing    │→ │ Data layer    │→ │ Output               │
│ interface    │  │ processing         │  │          │  │                  │  │               │  │                      │
│ React +      │  │ PDF/image upload → │  │ Python + │  │ LLM API +        │  │ PostgreSQL +  │  │ patient-friendly     │
│ Tailwind CSS │  │ PyMuPDF/OCR →      │  │ FastAPI  │  │ specialized AI   │  │ secure document│ │ instructions,        │
│              │  │ text extraction    │  │          │  │ agents           │  │ storage       │  │ medication schedule, │
│              │  │                    │  │          │  │                  │  │               │  │ follow-up plan,      │
│              │  │                    │  │          │  │                  │  │               │  │ dashboard            │
└──────────────┘  └────────────────────┘  └──────────┘  └──────────────────┘  └───────────────┘  └──────────────────────┘
```

## 2. Deployment / component view *(proposed)*

```
                    Browser (React SPA)
                    ├── Patient dashboard / Doctor review / Admin console
                    └── @heykoalaai/client  ───── WebRTC audio ─────┐
                           │ HTTPS (JWT)                            │
                           ▼                                        ▼
┌──────────────────── FastAPI backend ────────────────────┐   HeyKoala voice agent
│ API routers (auth, documents, review, dashboard, voice) │   (STT → LLM → TTS)
│ Voice integration:                                       │        │   ▲
│   • calls POST /webCall (X-API-Key, server-side only) ───┼────────┘   │
│   • /voice/config  ← agent-config webhook (POST) ────────┼────────────┤
│   • /voice/tools/* ← tool calls from agent ──────────────┼────────────┤
│   • /voice/events  ← call_event_webhook (POST) ──────────┼────────────┘
└───────────┬──────────────────────────────┬───────────────┘
            │ enqueue job                  │ SQL
            ▼                              ▼
   Pipeline worker (background)        PostgreSQL
   OCR (Tesseract/PaddleOCR, PyMuPDF)  + secure document storage
   Five-agent pipeline (LLM API)         (encrypted files)
   Web Push sender
```

Key points:

- **The document pipeline runs asynchronously** in a background worker. Uploads return
  right away, and the UI polls or subscribes for status. OCR and LLM calls can take far
  longer than an HTTP request should.
- **Voice is read-only over verified data.** The HeyKoala agent's tools call our
  backend, which serves only `verified`/`published` content for the one patient bound to
  that call.
- **Two separate LLM uses:**
  1. *Document pipeline LLM*: called by our backend. Provider is an open decision.
  2. *Voice agent LLM*: run by HeyKoala and selected through `llm_config` in the webhook
     response (e.g. `openai/gpt-5.4-mini` or `gemini-3.1-flash-lite`). See `API_INTEGRATION.md`.

## 3. Background job model *(proposed)*

For the MVP, a PostgreSQL-backed job table (`pipeline_jobs`) is polled by one worker
process. This avoids adding Redis or Celery to the stack. The worker uses
`SELECT … FOR UPDATE SKIP LOCKED` to claim jobs. Each pipeline stage is a separate job
step, so a failure can be retried at that stage.

## 4. The control layer: five agents, one verified patient experience

> The source document remains the anchor. Each agent has one job, and uncertainty
> moves toward review instead of being guessed away.

```
Source      Extraction   Organization   Simplification   VERIFICATION   Patient       Patient
document →  Agent      → Agent        → Agent          → GATE         → Assistance → dashboard
                                                            │           Agent
                                                            │ missing or conflicting detail
                                                            ▼
                                                     Professional review
```

### 4.1 Agent contracts

Each agent reads and writes **typed, schema-validated JSON** (Pydantic models). An agent
cannot change the output of earlier stages. It can only add data or raise flags.

| # | Agent | Input | Output | Must never |
|---|-------|-------|--------|-----------|
| 1 | **Extraction Agent** | Page text with character offsets (from PyMuPDF/OCR) | Raw items: `diagnosis`, `medication`, `follow_up`, `precaution`, `warning_sign`, `diet`, `activity`, `other`. Each item has `source_spans` and `confidence` | Fill in a value that is not in the text |
| 2 | **Organization Agent** | Extracted items | Normalized structures: medication fields split (name, strength, dose, route, frequency, timing, duration, with-food), a daily schedule draft, follow-up list with dates, grouped precautions | Infer a frequency or duration that was not stated (e.g. turning "BD" into specific clock times is allowed only through a documented, configurable mapping, and the mapping used is recorded) |
| 3 | **Simplification Agent** | Organized items + original text | A plain-language explanation for each item, at a target reading level, with the original text kept alongside | Add clinical advice, change a dose, or drop a caveat |
| 4 | **Verification Gate** | All of the above + source text | For each item: `verified` or a `review_flag` (`missing`, `ambiguous`, `conflict`, `low_ocr_confidence`, `simplification_drift`, `unsupported_claim`) | Pass an item without a matching source span |
| 5 | **Patient Assistance Agent** | Verified/published items + user question | An answer grounded in cited items, or a refusal/escalation | Answer from general knowledge or other patients' data |

### 4.2 Verification Gate rules

The gate combines **deterministic checks** with an **LLM cross-check**:

Deterministic (always run):
- Each item has at least one source span. The span text exists in the stored page text.
- Numbers (doses, strengths, dates, durations) in the organized and simplified output
  appear in the source span. A number that appears only in the output becomes an `unsupported_claim`.
- Medication present in the extraction but missing from the schedule becomes `missing`.
- The same medication listed with different doses or frequencies becomes `conflict`.
- OCR confidence below the threshold for a span becomes `low_ocr_confidence`.
- Dates that cannot be parsed, or follow-up dates in the past, become `ambiguous`.

LLM cross-check:
- "Does the simplified text say the same thing as the source span, with nothing added?"
  A "no" becomes `simplification_drift`.

Outcome:
- No open flags: the document becomes `verified`. It is published to the patient
  automatically, or after doctor approval if the hospital requires sign-off.
- Open flags: the document becomes `needs_review`. Unflagged items may be shown to the
  patient right away. Flagged items appear as "This detail is unclear in your document. Please
  confirm with your care team." until a doctor resolves them.

### 4.3 Professional review

- Reviewers are **verified doctors** of the hospital linked to the document (see
  `SECURITY.md` §5).
- The review UI shows the source page image with the highlighted span next to the
  agent output. The reviewer can **confirm**, **correct** (the corrected value is stored
  separately and the original agent output is kept), or **mark as not applicable**.
- Every action is written to `reviews` and `audit_logs`.
- Patient self-uploads with no linked hospital have no reviewer. Flagged items stay
  marked as unclear.

### 4.4 Patient Assistance Agent (text and voice)

- **Text chat:** the backend retrieves the patient's verified items and source snippets,
  then calls the document LLM with a constrained prompt. The response must cite item IDs,
  and answers without citations are rejected.
- **Voice:** a HeyKoala web call. The agent's `system_prompt` holds the safety rules,
  and its `tools` call backend endpoints that return verified items only. See
  `API_INTEGRATION.md` §6.
- Shared safety policy:
  - Only answer from the patient's verified content. Otherwise say "I don't see that in
    your discharge document. Please ask your doctor."
  - No diagnosis, no dose changes, no new advice.
  - If the user describes a warning sign or emergency symptoms, tell them to contact
    their doctor or local emergency services right away.

## 5. Patient discharge workflow

### 5.1 End-to-end flow

1. **Upload.** The patient uploads the document (or hospital staff upload it for a
   patient). The file is checked (type, size, page count), its hash is computed, and it
   is stored encrypted. A `discharge_documents` row is created with status `uploaded`.
2. **Extract text.** For each page, PyMuPDF extracts embedded text. If a page has little
   or no text, it is rendered to an image and OCR runs on it. The result is a
   `document_pages` row with text, character offsets, word boxes, and OCR confidence.
3. **Extraction Agent** produces raw items with source spans.
4. **Organization Agent** produces medications, schedule, follow-ups, and precautions.
5. **Simplification Agent** produces plain-language text for each item.
6. **Verification Gate** marks each item `verified` or raises `review_flags`.
7. **Professional review** (if flags exist and a reviewer is available).
8. **Publish.** The dashboard becomes available and reminders are created.
9. **Act.** The patient sees the daily medication schedule, follow-up plan,
   precautions, and warning signs, and can ask questions by text or voice. Web Push
   reminders fire for medication times and follow-ups.

### 5.2 Document status state machine

```
uploaded → extracting_text → extracting → organizing → simplifying → verifying
                                                                        │
                                       ┌────────────────────────────────┤
                                       ▼                                ▼
                                  needs_review ──(all flags resolved)→ verified → published
                                                                                     │
any processing state ──(error)──→ failed ──(retry)──→ previous state                 ▼
                                                                                  archived
uploaded/any ──(rejected: unreadable / not a discharge document)──→ rejected
```

| Status | Meaning |
|--------|---------|
| `uploaded` | File stored, job queued |
| `extracting_text` | PyMuPDF / OCR running |
| `extracting` / `organizing` / `simplifying` / `verifying` | Agent stage running |
| `needs_review` | At least one open review flag |
| `verified` | All items verified (or resolved by review) |
| `published` | Visible to patient as a recovery plan; reminders active |
| `failed` | Stage error; retryable |
| `rejected` | Not processable (unreadable, wrong document type) |
| `archived` | Recovery period over or superseded by a newer document |

### 5.3 Data shown on the patient dashboard

| Section | Source |
|---------|--------|
| "Your stay in simple words" | Simplified diagnosis/summary items |
| Today's medicines | `medication_schedules`, with original prescription text on tap |
| Follow-ups | `follow_ups` + reminders |
| Precautions, diet, activity | `instructions` |
| When to get help (warning signs) | `instructions` where `category = warning_sign`, always shown first if present |
| Unclear items | Open `review_flags`, shown as "ask your care team" |
| Ask a question | Text chat + "Talk to assistant" (voice) |

## 6. Cross-cutting concerns

- **Traceability:** `source_spans` link every item to (`document_page_id`, `char_start`,
  `char_end`, optional `bbox`). The UI can highlight the exact source.
- **Reproducibility:** each agent run stores the model ID, prompt version, input hash,
  and output in `agent_runs`.
- **Observability:** structured logs with request IDs and no PHI. Metrics include
  pipeline stage duration, flag rates per flag type, and webhook latency.
- **Configuration:** OCR engine, LLM provider/model, and voice STT/LLM/TTS options are set
  through environment variables (see `SETUP.md`).
