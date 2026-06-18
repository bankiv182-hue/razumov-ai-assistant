# Security operational notes (May 2026)

Quick reference for client integrations.

## CSRF
- Every unsafe HTTP method (POST/PUT/PATCH/DELETE) requires the
  `X-CSRF-Token` header. Token is issued via the `csrf_token` cookie on
  any GET response (e.g. `/healthz`).
- Exemptions: `/api/whatsapp/webhook` (HMAC-protected), `/login` (no
  session yet at submit time), `/healthz`.

### For native mobile (Expo) clients
1. On startup, perform `GET /dashboard/healthz` and store the
   `csrf_token` cookie.
2. On every unsafe request, send the same value as `X-CSRF-Token`
   header AND continue sending the cookie.

## Rate limits (per-user / per-IP)
| Path prefix             | Window | Max calls |
| ----------------------- | ------ | --------- |
| `/login`                | 60 s   | 10        |
| `/api/whatsapp/send`    | 60 s   | 30        |
| `/api/notes`            | 60 s   | 60        |
| `/api/tasks`            | 60 s   | 120       |

## Login
- Codes are 6 digits. Server stores `SHA-256(code)` only; max 5 attempts
  per token; generic error message on failure (no user enumeration).
- Successful login emits an `auth.login` audit event with masked metadata.

## Audit log
- Writes to logger `audit` and best-effort to `logs/audit.log`.
- All dict metadata is run through `services/redaction.py` first to mask
  secrets (`password`, `*_token`, `*_secret`, `api_key`, …), Bearer
  tokens, and `sk-…` OpenAI keys.

## Required secret
- `CREDENTIALS_ENCRYPTION_KEY` — base64 Fernet key for integration
  credentials at rest. Hard-fails in production if missing.
