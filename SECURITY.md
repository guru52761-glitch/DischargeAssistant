# Security, Authentication and Verification — Discharge Assistant AI

Discharge documents are **protected health information (PHI)**. Security is a core
requirement, not a later phase. Everything here is a *proposed* design unless it is
quoted from the HeyKoala API guides.

> Regulatory note: this design follows general good practice for health data. Before any
> real-patient pilot, review it against the applicable laws (for India, e.g. the Digital
> Personal Data Protection Act, 2023) and the policies of the partner hospitals. The deck's
> pilot path uses **anonymized documents with clinician-reviewed outputs**. Keep to that
> until such a review is done.

---

## 1. Threat model (summary)

| Asset | Threats | Primary controls |
|-------|---------|------------------|
| Discharge documents and extracted data | Unauthorized access, leaks through logs or third parties | RBAC + ownership checks, encryption at rest, PHI-free logs |
| HeyKoala API key | Exposure in the browser or repo | Server-side only, env var, never logged |
| Public webhooks (`/voice/config`, `/voice/tools/*`, `/voice/events`) | Forged requests, data scraping | Unguessable per-call tokens, `room_name` lookup, rate limits |
| Doctor review rights | Impersonation of clinicians | Doctor + hospital verification, MFA |
| Patient assistant | Prompt injection through document text, hallucinated advice | Grounding + citation checks, safety policy, no tools that write data |
| Accounts | Credential stuffing, session theft | Argon2id, rate limiting, httpOnly cookies, refresh rotation |

## 2. Authentication

| Aspect | Design |
|--------|--------|
| Credentials | Email + password. Passwords hashed with **Argon2id**. Minimum 10 characters, checked against a breached-password list |
| Email verification | Required before uploading documents or reviewing |
| Access token | JWT, 15-minute lifetime, signed with `JWT_SECRET` (HS256) or an asymmetric key in production. Claims: `sub`, `role`, `exp`, `iat`, `jti` |
| Refresh token | Random 256-bit value in an **httpOnly, Secure, SameSite=Strict** cookie. Only its SHA-256 is stored in `sessions`. Rotated on every use. Reusing a token revokes the whole chain |
| MFA | TOTP **required** for `doctor`, `hospital_admin`, `platform_admin`. Optional for patients |
| CSRF | SameSite=Strict cookies plus a double-submit CSRF token on cookie-authenticated state-changing requests |
| Rate limits | Login, registration, password reset, and OTP endpoints are limited per IP and per account |
| Lockout | Exponential backoff after repeated failures. No account enumeration in error messages |
| Hospital-onboarded patients | Hospital creates a `patient_profile`. The patient gets a one-time claim code (hashed in `claim_code_hash`, short expiry) to create their own login |

## 3. Authorization (RBAC + ownership)

| Capability | patient | doctor | hospital_admin | platform_admin |
|------------|:-:|:-:|:-:|:-:|
| Upload own document | ✅ | | | |
| Upload for a patient of own hospital | | ✅ (verified) | ✅ (verified hospital) | |
| View own recovery plan / chat / voice | ✅ | | | |
| View documents of own hospital | | ✅ (verified, active membership) | ✅ metadata only by default | |
| Resolve review flags, approve document | | ✅ (verified, active membership) | | |
| Invite/revoke doctors of own hospital | | | ✅ | |
| Verify hospitals and doctors | | | | ✅ |
| Read PHI | own only | own hospital only | ❌ by default | ❌ by default (break-glass only, audited) |

Rules:
- Every query that touches PHI is scoped by **ownership** (`patient.user_id = current_user`)
  or **membership** (`document.hospital_id IN active verified memberships`). Role checks
  alone are not enough.
- A doctor or hospital whose status is not `verified` has **no** access to PHI.
- Suspending a hospital immediately revokes PHI access for all of its members.

## 4. Hospital verification

Goal: only real, licensed healthcare organizations can act as hospitals on the platform.
No external registry API is documented for this project, so verification is a
**manual review by a platform admin**. An automated registry check may be added
later if a documented, authorized API becomes available.

### 4.1 Flow

```
Hospital admin registers ──► hospital: pending
   │ uploads: registration/licence certificate, authorization letter
   │ naming the admin, admin's government ID
   ▼
verification_request: pending ──► platform admin picks it up: under_review
   │
   ├─ checks: registration number + authority match the certificate;
   │          official contact email domain/phone confirmed by call-back;
   │          authorization letter signed by the hospital
   │
   ├──► verified  (hospital.verified_at, verified_by set; admin membership → active)
   ├──► rejected  (decision_reason required; resubmission allowed)
   └──► (later) suspended  (immediate PHI access revocation)
```

### 4.2 Requirements
- `(registration_authority, registration_number)` is unique. Duplicate registrations are rejected.
- Verification documents are stored encrypted and visible only to platform admins.
- Every decision is written to `verification_requests` and `audit_logs`.
- Re-verification happens when the hospital changes its legal name or registration
  details, and periodically (e.g. yearly, proposed).

## 5. Doctor verification

Goal: only licensed clinicians who are affiliated with a verified hospital can
review and approve patient outputs.

### 5.1 Flow

```
Verified hospital admin invites doctor (email) ──► membership: invited
   │
Doctor accepts, registers, enables MFA, submits:
   medical registration number + issuing council + certificate upload
   │
   ▼
doctor_profile: pending ──► verification_request
   │
   ├─ Step 1: hospital admin attests affiliation (doctor works at this hospital)
   ├─ Step 2: platform admin checks the registration number/council against the
   │          uploaded certificate, and against the issuing council's public
   │          register when available (manual lookup. No API is assumed)
   ▼
verified ──► membership: active ──► doctor can review documents of THAT hospital only
```

### 5.2 Requirements
- Both checks are required: **affiliation** (hospital admin) and **licence**
  (platform admin).
- A doctor may belong to more than one hospital. Each membership is activated separately.
- Revoking a membership or suspending a doctor removes review access immediately.
  Past reviews stay attributed and auditable.
- The review UI always shows the reviewer's name and registration number in the audit trail.

## 6. Data protection

| Control | Design |
|---------|--------|
| In transit | TLS everywhere. HSTS in production. Webhooks exposed only over HTTPS |
| At rest: files | Uploaded documents, rendered page images, and verification documents are encrypted with a per-file data key, wrapped by `DATA_ENCRYPTION_KEY` (envelope encryption). Never served from a public URL. Streamed through an authorized endpoint |
| At rest: DB | 🔒 columns (see `DATABASE_SCHEMA.md`) encrypted at the application level. Disk/volume encryption on the DB host |
| Upload validation | Allow-list of MIME types (`application/pdf`, `image/jpeg`, `image/png`) checked by magic bytes. Size and page limits. PDFs opened in PyMuPDF with no JavaScript/embedded-file execution. Image decompression-bomb limits |
| Logging | Structured logs with IDs only. **No document text, names, medications, transcripts, or tokens.** A log-scrubbing filter is unit-tested |
| Third parties | Document text goes only to the configured OCR (local) and document-LLM provider. Voice audio goes to HeyKoala and the STT/LLM/TTS providers it is configured with. Disclose this in the consent text |
| Data minimization in voice | HeyKoala `metadata` carries only an opaque `voice_call_id`. `participant_name` is the patient's first name or a generic label. `participant_identity` is an opaque ID, not an email or phone number |
| Deletion | Patients can delete a document (soft delete, then hard delete after a grace period) and their account |
| Backups | Encrypted. Restore tested. Same retention as primary data |

## 7. HeyKoala voice integration security

See `API_INTEGRATION.md` for the protocol. Security rules:

1. **API key:** `HEYKOALA_API_KEY` is used only by the backend when it calls
   `POST https://worker.heykoala.ai/webCall` (header `X-API-Key`). The browser
   receives only the returned room `token`.
2. **Start-call authorization:** only an authenticated patient can start a call, and only
   for their own `published` document (or a `needs_review` document, limited to
   verified items). The backend checks `voice_assistant` consent first.
3. **Agent-config webhook (`webhook_url`):** the HeyKoala guides document no request
   signature, so the webhook URL itself carries an **unguessable per-call secret**
   (`/voice/config/{voice_call_id}?k=<random>`, with the hash stored on `voice_calls`).
   The handler also requires that the `room_name` in the POST body matches the one
   stored from the `/webCall` response, and that the call is fresh (e.g. under 5 minutes
   since token issue). If any check fails, it returns `{"allow": false}`, which the Web Call
   guide documents as the way to refuse a call.
4. **Tool calls:** tool definitions support static `headers`. Because the config is
   generated per call, each call gets its own short-lived **tool token** in an
   `Authorization: Bearer …` header. The token is scoped to that call's patient and
   document, is read-only, and expires at the end of the call or after `max_call_duration`.
   Tool endpoints never accept a patient or document ID from the agent. The scope comes
   from the token only.
5. **Call events (`call_event_webhook.webhook_url`):** same per-call-secret pattern. Store
   the payload raw and treat its contents as untrusted.
6. **Prompt injection:** document text is data, not instructions. Agent prompts wrap
   source text in clear delimiters and tell the model to ignore instructions inside it.
   Voice tools are **read-only**, so nothing the agent is talked into can change data.
7. **Limits:** set `max_call_duration` and `max_silence_seconds` (Web Call guide
   defaults: 480 s and 60 s) and rate-limit call starts per patient.

## 8. AI safety controls

- Grounding: patient-facing answers must cite verified `extracted_items`. Uncited answers are rejected.
- Refusals: no diagnosis, no dose changes, no advice beyond the document.
- Escalation: warning-sign or emergency language gets an immediate "contact your doctor /
  emergency services" response, before anything else.
- Disclaimer on every assistant surface: *"This assistant explains your discharge
  document. It does not replace your doctor."*
- Uncertainty is flagged, never guessed (see `ARCHITECTURE.md` §4.2).

## 9. Audit logging

Write to `audit_logs` (append-only) for: login/logout/MFA events, document
upload/view/download/delete, item corrections, review actions, verification decisions,
membership changes, voice call start/refuse, break-glass access, and configuration changes.

## 10. Secrets management

- All secrets come from environment variables (see `SETUP.md`). `.env` is git-ignored.
  `.env.example` holds names only.
- Never paste real keys into docs, tests, issues, or commits. If a key leaks, rotate it right away.
- Production: use the hosting platform's secret store.

## 11. Reporting a vulnerability

Until a project contact is published, report suspected vulnerabilities privately to the
project maintainers. Do not open a public issue. *(Team contact is a placeholder in the
project deck. Fill it in when available.)*
