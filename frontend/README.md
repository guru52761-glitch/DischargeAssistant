# Frontend — React + Tailwind

```bash
npm install
npm run dev      # http://localhost:5180 (proxies /api -> http://127.0.0.1:8000)
npm test         # vitest + Testing Library
npm run build    # production bundle
```

`vite.config.ts` binds `0.0.0.0`, sets `allowedHosts: true` and proxies `/api` to the
backend, so the app works unchanged behind sandbox/preview proxy hosts. Override the
target with `VITE_PROXY_TARGET`, or point the browser at an absolute backend with
`VITE_API_BASE_URL` (default `/api/v1`).

## Structure

| Path | Purpose |
|------|---------|
| `src/api/` | Typed API client (token storage, refresh-once-on-401), endpoint wrappers, types |
| `src/auth/` | Auth context, role-based route guard, `homeForRole` |
| `src/app/` | Router, app shell with role-aware navigation |
| `src/features/landing/` | Marketing page, login (one-click demo accounts), registration |
| `src/features/dashboard/` | Home overview, document cards, plan page, source drawer, impact panel |
| `src/features/upload/` | Drag-and-drop upload with validation |
| `src/features/assistant/` | Text chat with citations, suggestion chips, voice entry point |
| `src/features/voice/` | `@heykoalaai/client` wrapper: consent → token → status/transcript/error UI |
| `src/features/review/` | Doctor queue and per-flag review with source quote, decisions, approve |
| `src/features/hospital/` | Hospital console: documents, upload-for-patient, doctor attestation |
| `src/features/admin/` | Platform-admin stats and verification decisions |
| `src/features/settings/` | Consents, MFA enrolment, doctor registration submission |
| `public/service-worker.js` | Web Push handler (PHI-free payloads) |

## UI rules implemented

- Warning signs always render before everything else on the plan.
- Unclear items are labelled, never filled in; source quotes are one tap away.
- The disclaimer "This assistant explains your discharge document. It does not replace
  your doctor." appears on the landing page, dashboard, assistant, plan, and settings.
- Minimum 16 px body text, visible focus rings, semantic landmarks and labels.
