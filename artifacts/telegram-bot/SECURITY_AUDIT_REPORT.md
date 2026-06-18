# Security Audit Report — May 12, 2026

Comprehensive 10-priority audit of the Telegram AI assistant + FastAPI dashboard.
All changes are **additive** (no destructive migrations, no API breakage).
14/14 unit tests pass; dashboard restarts cleanly; CSRF returns 403 on
unprotected POSTs as expected.

---

## P1 — Secrets & Crypto ✅
- `.gitignore` extended; `.env.example` published.
- New `CREDENTIALS_ENCRYPTION_KEY` (Fernet/MultiFernet) replaces SESSION_SECRET-derived
  key for integration credentials. Hard-fails on missing key in production.
- Old key kept as MultiFernet secondary so existing rows still decrypt; new
  writes use the rotated key.

## P2 — Telegram HTML Escape ✅
- New `utils/html.py::h()` central escaper.
- All user-controlled strings in `utils/formatters.py`, `handlers/tasks.py`,
  `handlers/notes.py`, `handlers/whatsapp.py`, `handlers/start.py`,
  `services/reminder_service.py` are escaped before being sent with
  `parse_mode=HTML`. Eliminates HTML-injection vector inside Telegram bot.

## P3 — Web: CSRF + rate limit + hashed login ✅
- `web/csrf.py` — double-submit cookie middleware (cookie + `X-CSRF-Token`
  header). Exempt: `/api/whatsapp/webhook`, `/login`, `/healthz`. SameSite=Lax,
  Secure in production.
- `web/ratelimit.py` — in-memory token-bucket. Defaults: `/login` 10/min,
  `/api/whatsapp/send` 30/min, `/api/notes` 60/min, `/api/tasks` 120/min.
  Returns `429 {"detail":"rate_limited"}`.
- `web/pages.py` rewritten:
  - SHA-256 hashed login codes (`LoginToken.code_hash`); legacy plaintext
    fallback supported during one-shot verification only.
  - `MAX_LOGIN_ATTEMPTS = 5` per token; generic error message — no enumeration.
  - Login outcomes recorded via `services.audit.log_event`.
- `base.html` JS shim auto-attaches `X-CSRF-Token` to every POST/PUT/PATCH/DELETE
  fetch using the cookie value.
- Middleware order in `web/app.py` corrected: SessionMiddleware outermost,
  then CSRF, then RateLimit, then StripPath. `request.session` is now available
  to all middleware.

## P4 — Pydantic input validation ✅
- New `web/schemas.py` with strict models: `TaskCreateBody`, `TaskUpdateBody`,
  `NoteCreateBody`, `HabitCreateBody`, `WhatsAppContactBody`,
  `WhatsAppAccountBody`, `WhatsAppSendBody`, `ActiveWorkspaceBody`,
  `WorkspacePatchBody`, `InvitationCreateBody`, `MemberRoleBody`,
  `InvitationAcceptBody`, `SenderRuleBody`. All have `extra='forbid'` and
  field-level length/format constraints (e.g. phone digits-only, email length,
  role enum).
- `web/api.py`: 14 endpoints converted from `dict = Body(...)` to typed
  Pydantic bodies. Remaining `dict` payloads (`/senders`, `/integrations`)
  retain manual validation with explicit length caps to keep encrypted-creds
  passthrough intact.

## P5 — RBAC consistency ✅
- Membership role checks remain in `services/permissions.py` and are enforced
  by the `require_permission(...)` dependency on every workspace mutation.
- Verified: `workspace_update`, `workspace_member_role`, `workspace_member_remove`,
  `workspace_invite_create`, `workspace_invite_revoke` all gated.
  `workspace.member.role_change`, `workspace.invitation.create/accept`,
  `workspace.switch` produce audit events.

## P6 — Webhook idempotency / processing status ✅
- Model: `ExternalMessage.process_status` (pending/processing/done/error/skipped),
  `process_attempts`, `last_process_error`. Migration column adds, no
  backfill needed (defaults take over).
- `WhatsAppMessage.external_id` already unique; webhook still dedups by
  SHA-256(body) for retry safety.
- Per-account `asyncio.Lock` already in inbox sync prevents concurrent
  duplicate processing.

## P7 — LLM safety wrapper ✅
- New `services/llm.py` with `chat_text` / `chat_json`:
  - Hard `timeout` (default 30 s), bounded `max_tokens`, automatic retries
    with exponential backoff on transient errors.
  - JSON path tolerant of code-fenced replies; falls back to `default` on
    parse failure rather than crashing.
- `services/ai_service.py` fully refactored — every public function
  (`parse_task_from_text`, `get_director_advice`, `build_day_plan`,
  `build_weekly_strategy`, `get_smart_notification`, `analyze_email_for_actions`,
  `analyze_event_for_prep`, `summarize_email`, `structure_note`, `parse_note`,
  `embed_text`, `semantic_rank_notes`, `rank_message_importance`) goes through
  the wrapper. Public surface preserved.

## P8 — Reminder idempotency ✅
- `Task.reminder_sent_at` column. Reminder service refuses to send twice and
  is reset to `NULL` when a task is reopened (PATCH /api/tasks/{id}
  `is_done: false`).

## P9 — Audit log + redaction ✅
- `services/redaction.py` masks secret-like keys (`password`, `*_token`,
  `*_secret`, `api_key`, `cookie`, `authorization`, `client_secret`,
  `refresh_token`, `access_token`) and free-text patterns (Bearer tokens,
  `sk-…` OpenAI keys).
- `services/audit.py::log_event(...)` writes structured JSON to logger
  `audit` and (best-effort) `logs/audit.log`. All dict metadata is
  redacted before serialization.
- Wired on: login (success/fail/blocked), `integration.upsert/delete`,
  `whatsapp.account.upsert`, `whatsapp.send`, `suggestion.confirm/reject`,
  `workspace.switch`, `workspace.member.role_change`,
  `workspace.invitation.create/accept`.

## P10 — Pytest test suite ✅
- `tests/test_security.py` — 14 tests covering: HTML escape, redaction
  (dict + free-text + OpenAI keys + Bearer tokens), SHA-256 login
  hashing, Pydantic phone / max-length / role validation, CSRF
  middleware (block + allow with cookie), and rate-limit middleware
  (429 after threshold).
- `pytest>=8.0` added to `requirements.txt`.

---

## Operational notes

### Required new secret
- `CREDENTIALS_ENCRYPTION_KEY` — base64 Fernet key. **Must be set in
  production.** Old `SESSION_SECRET`-derived key remains supported for
  decryption (MultiFernet).

### Native mobile (Expo) clients
- The Expo app must `GET /dashboard/healthz` (or any GET) once on launch to
  receive the `csrf_token` cookie, then echo it as `X-CSRF-Token` on every
  POST/PATCH/DELETE. The web JS shim already does this transparently for the
  dashboard.

### Leaked SQLite snapshots in git history
- `bot_data.db` plus two backups are still tracked. Removing them requires
  destructive `git rm --cached` + history rewrite (`git filter-repo`).
  This must be initiated by the user as a Project Task — Agent cannot run
  destructive git commands directly.

### Migration
- All schema changes are additive: `LoginToken.code_hash/attempts/used_at`,
  `ExternalMessage.process_status/process_attempts/last_process_error`,
  `Task.reminder_sent_at`. `database/migration.py` runs them idempotently
  on every startup. Verified clean run on Postgres.

### Deployment
- After this PR the deploy at `https://a-razumov-assist.replit.app/dashboard`
  needs `CREDENTIALS_ENCRYPTION_KEY` to be set; otherwise startup fails
  fast with a clear message.
