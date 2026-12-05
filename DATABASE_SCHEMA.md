# Database Schema — Discharge Assistant AI

**Engine:** PostgreSQL (from the project stack).
**Status:** *proposed* design. Nothing has been migrated yet. When implementation starts,
manage changes with Alembic migrations and keep this file in sync.

## Conventions

- Primary keys: `id UUID DEFAULT gen_random_uuid()` (`pgcrypto`).
- Every table has `created_at TIMESTAMPTZ NOT NULL DEFAULT now()`. Mutable tables also
  have `updated_at TIMESTAMPTZ`.
- Enums are PostgreSQL `ENUM` types (listed in §9) so values stay consistent with
  `ARCHITECTURE.md`.
- Soft delete is done with `deleted_at TIMESTAMPTZ NULL` where noted. Hard delete is
  reserved for data-erasure requests.
- **PHI columns** are marked 🔒. They are encrypted at the application level
  (envelope encryption, key from `DATA_ENCRYPTION_KEY`) or stored only in encrypted file storage.
- Foreign keys use `ON DELETE RESTRICT` unless stated otherwise.

## Entity-relationship overview

```
hospitals 1─* hospital_memberships *─1 users 1─1 doctor_profiles
    │                                     │
    │                                     ├─1 patient_profiles
    │                                     ├─* sessions / push_subscriptions / consents
    │                                     └─* verification_requests 1─* verification_documents
    │
    └─* discharge_documents *─1 patient_profiles
              │
              ├─* document_pages
              ├─* pipeline_jobs
              ├─* agent_runs
              ├─* extracted_items 1─* source_spans
              │        ├─1 medications 1─* medication_schedules
              │        ├─1 follow_ups
              │        ├─1 instructions
              │        └─* review_flags 1─* reviews
              ├─* reminders
              ├─* chat_messages
              └─* voice_calls 1─* voice_call_events

audit_logs (references any entity)
```

---

## 1. Identity and access

### `users`
| Column | Type | Notes |
|--------|------|-------|
| id | UUID PK | |
| email | CITEXT UNIQUE NOT NULL | |
| phone | TEXT NULL 🔒 | E.164 |
| password_hash | TEXT NOT NULL | Argon2id |
| full_name | TEXT NOT NULL 🔒 | |
| role | `user_role` NOT NULL | `patient`, `doctor`, `hospital_admin`, `platform_admin` |
| email_verified_at | TIMESTAMPTZ NULL | |
| is_active | BOOLEAN NOT NULL DEFAULT true | |
| mfa_secret | TEXT NULL 🔒 | TOTP; required for doctor/admin roles |
| last_login_at | TIMESTAMPTZ NULL | |
| created_at / updated_at / deleted_at | TIMESTAMPTZ | |

### `sessions`
Refresh-token sessions (see `SECURITY.md` §2).
| Column | Type | Notes |
|--------|------|-------|
| id | UUID PK | |
| user_id | UUID FK → users ON DELETE CASCADE | |
| refresh_token_hash | TEXT UNIQUE NOT NULL | SHA-256 of the token; raw token never stored |
| user_agent | TEXT | |
| ip_address | INET | |
| expires_at | TIMESTAMPTZ NOT NULL | |
| revoked_at | TIMESTAMPTZ NULL | |
| replaced_by | UUID NULL FK → sessions | rotation chain |

### `consents`
| Column | Type | Notes |
|--------|------|-------|
| id | UUID PK | |
| user_id | UUID FK → users | |
| consent_type | `consent_type` | `terms`, `data_processing`, `voice_assistant`, `transcript_storage`, `push_notifications` |
| version | TEXT NOT NULL | version of the consent text |
| granted_at | TIMESTAMPTZ NOT NULL | |
| withdrawn_at | TIMESTAMPTZ NULL | |

## 2. Hospitals, doctors and verification

### `hospitals`
| Column | Type | Notes |
|--------|------|-------|
| id | UUID PK | |
| name | TEXT NOT NULL | |
| registration_number | TEXT NOT NULL | Registration/licence ID as issued by the relevant authority |
| registration_authority | TEXT NOT NULL | Issuing authority name |
| address_line, city, state, postal_code, country | TEXT | |
| contact_email | CITEXT NOT NULL | |
| contact_phone | TEXT | |
| verification_status | `verification_status` NOT NULL DEFAULT `pending` | `pending`, `under_review`, `verified`, `rejected`, `suspended` |
| verified_at | TIMESTAMPTZ NULL | |
| verified_by | UUID NULL FK → users | platform admin |
| requires_doctor_signoff | BOOLEAN NOT NULL DEFAULT true | If true, `verified` documents need doctor approval before `published` |
| UNIQUE (registration_authority, registration_number) | | |

### `hospital_memberships`
| Column | Type | Notes |
|--------|------|-------|
| id | UUID PK | |
| hospital_id | UUID FK → hospitals | |
| user_id | UUID FK → users | |
| membership_role | `membership_role` | `doctor`, `hospital_admin` |
| status | `membership_status` | `invited`, `active`, `revoked` |
| invited_by | UUID FK → users NULL | |
| UNIQUE (hospital_id, user_id) | | |

### `doctor_profiles`
| Column | Type | Notes |
|--------|------|-------|
| user_id | UUID PK FK → users | |
| medical_registration_number | TEXT NOT NULL | |
| registration_council | TEXT NOT NULL | Issuing medical council |
| registration_year | INT NULL | |
| specialization | TEXT NULL | |
| verification_status | `verification_status` NOT NULL DEFAULT `pending` | |
| verified_at | TIMESTAMPTZ NULL | |
| verified_by | UUID NULL FK → users | |
| UNIQUE (registration_council, medical_registration_number) | | |

### `verification_requests`
One row per verification attempt for a hospital or doctor.
| Column | Type | Notes |
|--------|------|-------|
| id | UUID PK | |
| subject_type | `verification_subject` | `hospital`, `doctor` |
| subject_id | UUID NOT NULL | hospitals.id or users.id |
| submitted_by | UUID FK → users | |
| status | `verification_status` | |
| reviewer_id | UUID NULL FK → users | platform admin (hospital) or verified hospital admin + platform admin (doctor) |
| decision_reason | TEXT NULL | required for `rejected` / `suspended` |
| submitted_at / decided_at | TIMESTAMPTZ | |

### `verification_documents`
| Column | Type | Notes |
|--------|------|-------|
| id | UUID PK | |
| verification_request_id | UUID FK → verification_requests ON DELETE CASCADE | |
| document_kind | TEXT | e.g. `hospital_registration_certificate`, `medical_registration_certificate`, `government_id`, `authorization_letter` |
| storage_key | TEXT NOT NULL 🔒 | path in encrypted storage |
| sha256 | TEXT NOT NULL | |
| mime_type | TEXT NOT NULL | |

## 3. Patients and discharge documents

### `patient_profiles`
| Column | Type | Notes |
|--------|------|-------|
| id | UUID PK | |
| user_id | UUID NULL UNIQUE FK → users | NULL when created by a hospital before the patient claims the account |
| date_of_birth | DATE NULL 🔒 | |
| preferred_language | TEXT NOT NULL DEFAULT `en-IN` | BCP-47; used for STT/TTS selection |
| timezone | TEXT NOT NULL DEFAULT `Asia/Kolkata` | for reminders |
| claim_code_hash | TEXT NULL | one-time code for patients onboarded by a hospital |

### `discharge_documents`
| Column | Type | Notes |
|--------|------|-------|
| id | UUID PK | |
| patient_id | UUID FK → patient_profiles | |
| hospital_id | UUID NULL FK → hospitals | NULL for patient self-uploads |
| uploaded_by | UUID FK → users | |
| original_filename | TEXT 🔒 | |
| storage_key | TEXT NOT NULL 🔒 | encrypted file storage |
| mime_type | TEXT NOT NULL | `application/pdf`, `image/jpeg`, `image/png` |
| sha256 | TEXT NOT NULL | dedupe + integrity |
| page_count | INT | |
| status | `document_status` NOT NULL DEFAULT `uploaded` | see §9 and ARCHITECTURE §5.2 |
| status_reason | TEXT NULL | error/rejection reason (no PHI) |
| discharge_date | DATE NULL | extracted, verified |
| approved_by | UUID NULL FK → users | doctor sign-off |
| approved_at / published_at / archived_at | TIMESTAMPTZ NULL | |
| deleted_at | TIMESTAMPTZ NULL | |

### `document_pages`
| Column | Type | Notes |
|--------|------|-------|
| id | UUID PK | |
| document_id | UUID FK → discharge_documents ON DELETE CASCADE | |
| page_number | INT NOT NULL | 1-based |
| extraction_method | `extraction_method` | `pymupdf_text`, `tesseract`, `paddleocr` |
| text | TEXT NOT NULL 🔒 | canonical text; source spans index into this |
| words | JSONB 🔒 | `[{text, char_start, char_end, bbox:[x0,y0,x1,y1], confidence}]` |
| mean_confidence | NUMERIC(4,3) NULL | OCR only |
| image_storage_key | TEXT NULL 🔒 | rendered page image for the review UI |
| UNIQUE (document_id, page_number) | | |

## 4. Pipeline and agents

### `pipeline_jobs`
| Column | Type | Notes |
|--------|------|-------|
| id | UUID PK | |
| document_id | UUID FK → discharge_documents ON DELETE CASCADE | |
| stage | `pipeline_stage` | `text_extraction`, `extraction`, `organization`, `simplification`, `verification` |
| status | `job_status` | `queued`, `running`, `succeeded`, `failed` |
| attempts | INT NOT NULL DEFAULT 0 | |
| run_after | TIMESTAMPTZ NOT NULL DEFAULT now() | backoff |
| locked_at / locked_by | TIMESTAMPTZ / TEXT | worker claim |
| last_error | TEXT NULL | no PHI |

### `agent_runs`
| Column | Type | Notes |
|--------|------|-------|
| id | UUID PK | |
| document_id | UUID FK → discharge_documents ON DELETE CASCADE | |
| agent | `agent_name` | `extraction`, `organization`, `simplification`, `verification`, `patient_assistance` |
| model_provider / model_id | TEXT | |
| prompt_version | TEXT NOT NULL | |
| input_sha256 | TEXT NOT NULL | |
| output | JSONB 🔒 | validated agent output |
| token_usage | JSONB NULL | |
| duration_ms | INT | |
| status | `job_status` | |

## 5. Extracted content (traceable)

### `extracted_items`
The central traceable unit. Every patient-facing fact is an item.
| Column | Type | Notes |
|--------|------|-------|
| id | UUID PK | |
| document_id | UUID FK → discharge_documents ON DELETE CASCADE | |
| item_type | `item_type` | `diagnosis`, `summary`, `medication`, `follow_up`, `precaution`, `warning_sign`, `diet`, `activity`, `other` |
| raw_text | TEXT NOT NULL 🔒 | verbatim from source |
| simplified_text | TEXT NULL 🔒 | Simplification Agent output |
| corrected_text | TEXT NULL 🔒 | doctor correction (agent output preserved) |
| confidence | NUMERIC(4,3) | |
| status | `item_status` | `pending`, `verified`, `flagged`, `corrected`, `not_applicable` |
| display_order | INT | |
| created_by_run | UUID FK → agent_runs | |

### `source_spans`
| Column | Type | Notes |
|--------|------|-------|
| id | UUID PK | |
| item_id | UUID FK → extracted_items ON DELETE CASCADE | |
| page_id | UUID FK → document_pages | |
| char_start / char_end | INT NOT NULL | offsets into `document_pages.text`; CHECK `char_end > char_start` |
| bbox | NUMERIC[4] NULL | union of word boxes |
| quoted_text | TEXT NOT NULL 🔒 | must equal `substring(text, char_start+1, char_end-char_start)`; checked by the Verification Gate |

### `medications`
| Column | Type | Notes |
|--------|------|-------|
| item_id | UUID PK FK → extracted_items ON DELETE CASCADE | |
| name | TEXT NOT NULL 🔒 | as written |
| strength | TEXT NULL | e.g. "500 mg" |
| dose | TEXT NULL | e.g. "1 tablet" |
| route | TEXT NULL | oral, topical, … |
| frequency_text | TEXT NULL | verbatim, e.g. "BD", "1-0-1" |
| frequency_code | TEXT NULL | normalized code, set only through the documented mapping |
| timing_notes | TEXT NULL | "after food", "at bedtime" |
| with_food | BOOLEAN NULL | NULL = not stated |
| duration_text | TEXT NULL | verbatim |
| duration_days | INT NULL | NULL = not stated (never guessed) |
| start_date / end_date | DATE NULL | |

### `medication_schedules`
| Column | Type | Notes |
|--------|------|-------|
| id | UUID PK | |
| medication_item_id | UUID FK → medications ON DELETE CASCADE | |
| time_of_day | TIME NOT NULL | |
| slot_label | TEXT | `morning`, `afternoon`, `night`, … |
| mapping_rule | TEXT NOT NULL | which frequency→time rule produced this (traceability) |
| patient_adjusted | BOOLEAN NOT NULL DEFAULT false | patient may shift times within the slot |

### `follow_ups`
| Column | Type | Notes |
|--------|------|-------|
| item_id | UUID PK FK → extracted_items ON DELETE CASCADE | |
| with_whom | TEXT NULL 🔒 | doctor/department |
| scheduled_date | DATE NULL | |
| scheduled_time | TIME NULL | |
| relative_text | TEXT NULL | verbatim e.g. "after 7 days" |
| location | TEXT NULL | |
| purpose | TEXT NULL 🔒 | e.g. "suture removal", "blood test" |

### `instructions`
Precautions, warning signs, diet, activity, diagnosis/summary details.
| Column | Type | Notes |
|--------|------|-------|
| item_id | UUID PK FK → extracted_items ON DELETE CASCADE | |
| category | `item_type` | subset: `diagnosis`, `summary`, `precaution`, `warning_sign`, `diet`, `activity`, `other` |
| urgency | `urgency` NULL | `routine`, `contact_doctor`, `emergency`. Set only when the source states it |

## 6. Verification and review

### `review_flags`
| Column | Type | Notes |
|--------|------|-------|
| id | UUID PK | |
| item_id | UUID NULL FK → extracted_items ON DELETE CASCADE | NULL for document-level flags |
| document_id | UUID FK → discharge_documents ON DELETE CASCADE | |
| flag_type | `flag_type` | `missing`, `ambiguous`, `conflict`, `low_ocr_confidence`, `simplification_drift`, `unsupported_claim` |
| detail | TEXT NOT NULL | machine-generated explanation |
| raised_by | `agent_name` | |
| status | `flag_status` | `open`, `resolved`, `dismissed` |

### `reviews`
| Column | Type | Notes |
|--------|------|-------|
| id | UUID PK | |
| flag_id | UUID NULL FK → review_flags | |
| item_id | UUID FK → extracted_items | |
| reviewer_id | UUID FK → users | must be a verified doctor with an active membership in the document's hospital |
| action | `review_action` | `confirm`, `correct`, `not_applicable`, `approve_document` |
| previous_value / new_value | JSONB 🔒 | |
| comment | TEXT NULL 🔒 | |

## 7. Patient engagement

### `reminders`
| Column | Type | Notes |
|--------|------|-------|
| id | UUID PK | |
| document_id | UUID FK → discharge_documents ON DELETE CASCADE | |
| patient_id | UUID FK → patient_profiles | |
| reminder_type | `reminder_type` | `medication`, `follow_up` |
| source_item_id | UUID FK → extracted_items | |
| fire_at | TIMESTAMPTZ NOT NULL | |
| recurrence | TEXT NULL | RRULE for medication doses |
| status | `reminder_status` | `scheduled`, `sent`, `acknowledged`, `cancelled` |

### `push_subscriptions`
| Column | Type | Notes |
|--------|------|-------|
| id | UUID PK | |
| user_id | UUID FK → users ON DELETE CASCADE | |
| endpoint | TEXT UNIQUE NOT NULL | Web Push endpoint |
| p256dh / auth | TEXT NOT NULL | subscription keys |
| revoked_at | TIMESTAMPTZ NULL | |

Push payloads contain **no PHI**. Example: "You have a medicine reminder". The details
are shown after the user opens the authenticated app.

### `chat_messages`
| Column | Type | Notes |
|--------|------|-------|
| id | UUID PK | |
| patient_id | UUID FK → patient_profiles | |
| document_id | UUID FK → discharge_documents | |
| role | TEXT | `user`, `assistant` |
| content | TEXT 🔒 | |
| cited_item_ids | UUID[] | must be non-empty for substantive assistant answers |
| refusal_reason | TEXT NULL | `not_in_document`, `medical_advice`, `emergency_escalation` |

## 8. Voice calls (HeyKoala)

### `voice_calls`
| Column | Type | Notes |
|--------|------|-------|
| id | UUID PK | our call ID; also sent in HeyKoala `metadata` |
| patient_id | UUID FK → patient_profiles | |
| document_id | UUID FK → discharge_documents | |
| started_by | UUID FK → users | |
| participant_identity | TEXT NOT NULL | the value sent to `/webCall` (opaque, not PHI) |
| room_name | TEXT UNIQUE NULL | from `/webCall` response. The Web Call guide says to keep it to fetch the recording later, but that API is not documented |
| agent_name | TEXT NULL | from `/webCall` response |
| tool_token_hash | TEXT NOT NULL | SHA-256 of the per-call tool token (see API_INTEGRATION §6.3) |
| tool_token_expires_at | TIMESTAMPTZ NOT NULL | |
| config_served_at | TIMESTAMPTZ NULL | when our webhook answered the agent |
| status | `voice_call_status` | `requested`, `token_issued`, `configured`, `active`, `ended`, `failed`, `refused` |
| ended_at | TIMESTAMPTZ NULL | |
| duration_seconds | INT NULL | |

### `voice_call_events`
| Column | Type | Notes |
|--------|------|-------|
| id | UUID PK | |
| voice_call_id | UUID NULL FK → voice_calls | matched by `room_name` |
| room_name | TEXT | |
| event_type | TEXT | documented values: `room_started`, `room_finished`, `participant_joined`, `participant_left` |
| payload | JSONB | stored raw. The payload shape is **not documented** |
| received_at | TIMESTAMPTZ NOT NULL DEFAULT now() | |

### `voice_transcripts` *(only if `transcript_storage` consent is granted)*
| Column | Type | Notes |
|--------|------|-------|
| id | UUID PK | |
| voice_call_id | UUID FK → voice_calls ON DELETE CASCADE | |
| speaker | TEXT | from client SDK `transcript` event `t.speaker` |
| text | TEXT 🔒 | `t.text` (final segments only) |
| spoken_at | TIMESTAMPTZ | |

## 9. Audit

### `audit_logs` (append-only)
| Column | Type | Notes |
|--------|------|-------|
| id | BIGSERIAL PK | |
| actor_user_id | UUID NULL | NULL for system/webhook |
| actor_type | TEXT | `user`, `system`, `heykoala_webhook` |
| action | TEXT | e.g. `document.view`, `item.correct`, `doctor.verify` |
| entity_type / entity_id | TEXT / UUID | |
| ip_address | INET NULL | |
| details | JSONB | **no PHI**. IDs and field names only |
| created_at | TIMESTAMPTZ | |

The application database role has `INSERT`/`SELECT` only on this table. It cannot update or delete rows.

## 10. Enum reference

```sql
CREATE TYPE user_role           AS ENUM ('patient','doctor','hospital_admin','platform_admin');
CREATE TYPE verification_status AS ENUM ('pending','under_review','verified','rejected','suspended');
CREATE TYPE verification_subject AS ENUM ('hospital','doctor');
CREATE TYPE membership_role     AS ENUM ('doctor','hospital_admin');
CREATE TYPE membership_status   AS ENUM ('invited','active','revoked');
CREATE TYPE consent_type        AS ENUM ('terms','data_processing','voice_assistant','transcript_storage','push_notifications');
CREATE TYPE document_status     AS ENUM ('uploaded','extracting_text','extracting','organizing','simplifying',
                                         'verifying','needs_review','verified','published','failed','rejected','archived');
CREATE TYPE extraction_method   AS ENUM ('pymupdf_text','tesseract','paddleocr');
CREATE TYPE pipeline_stage      AS ENUM ('text_extraction','extraction','organization','simplification','verification');
CREATE TYPE job_status          AS ENUM ('queued','running','succeeded','failed');
CREATE TYPE agent_name          AS ENUM ('extraction','organization','simplification','verification','patient_assistance');
CREATE TYPE item_type           AS ENUM ('diagnosis','summary','medication','follow_up','precaution','warning_sign','diet','activity','other');
CREATE TYPE item_status         AS ENUM ('pending','verified','flagged','corrected','not_applicable');
CREATE TYPE urgency             AS ENUM ('routine','contact_doctor','emergency');
CREATE TYPE flag_type           AS ENUM ('missing','ambiguous','conflict','low_ocr_confidence','simplification_drift','unsupported_claim');
CREATE TYPE flag_status         AS ENUM ('open','resolved','dismissed');
CREATE TYPE review_action       AS ENUM ('confirm','correct','not_applicable','approve_document');
CREATE TYPE reminder_type       AS ENUM ('medication','follow_up');
CREATE TYPE reminder_status     AS ENUM ('scheduled','sent','acknowledged','cancelled');
CREATE TYPE voice_call_status   AS ENUM ('requested','token_issued','configured','active','ended','failed','refused');
```

## 11. Key indexes

- `discharge_documents (patient_id, status)`, `(hospital_id, status)`
- `extracted_items (document_id, item_type, status)`
- `review_flags (document_id) WHERE status = 'open'`
- `pipeline_jobs (status, run_after) WHERE status = 'queued'`
- `reminders (fire_at) WHERE status = 'scheduled'`
- `voice_calls (room_name)`, `voice_call_events (room_name)`
- `audit_logs (entity_type, entity_id, created_at)`

## 12. Retention *(proposed. Confirm with the user and legal advisors)*

| Data | Retention |
|------|-----------|
| Discharge files, pages, items | Until the patient deletes them or the account is closed |
| Voice transcripts | Only with consent; deleted after a configurable period |
| Voice call events | 90 days |
| Audit logs | Kept longer than PHI. They contain no PHI |
| Verification documents | For as long as the hospital/doctor account exists, plus the regulatory period |
