# Security Notes

This document is the contract for handling secrets and sensitive files in this
repo. Read it before changing anything that touches `.env`, the database file,
or stored credentials.

## Files that MUST NOT be committed

- `.env`, `.env.local`, `.env.production`, etc. (only `env.example` is tracked)
- `*.db`, `*.sqlite`, `*.sqlite3` and any `*.bak*` / `*.dump` next to them —
  the local SQLite database holds real user data, OAuth tokens (encrypted),
  email metadata, WhatsApp message bodies, etc.
- `logs/`, `*.log`
- `__pycache__/`, `.pytest_cache/`, `.ruff_cache/`, `.mypy_cache/`, `.coverage`
- `attached_assets/` (user-uploaded files used during chat sessions only)

`.gitignore` enforces this. Do not weaken those rules.

## Historical leak — action required

The following files were committed in earlier history and are now untracked
going forward, but the historical commits still contain them:

- `artifacts/telegram-bot/bot_data.db`
- `artifacts/telegram-bot/bot_data.db.bak.1776715977`
- `artifacts/telegram-bot/bot_data.db.bak.multitenant.1776768349`

**Required follow-up (manual, destructive — must be done in a Project Task):**

1. Run `git rm --cached artifacts/telegram-bot/bot_data.db*` and commit so the
   files stop being tracked. They stay on disk so the running bot keeps
   working, and `.gitignore` prevents re-adding them.
2. If the repo is or has been pushed to a remote (GitHub etc.), assume the DB
   contents are compromised and rotate **every** secret listed below.
3. Optionally rewrite history with `git filter-repo` / BFG to purge the blobs.
   Coordinate with anyone else who has a clone — they will need to re-clone.

## Secrets to rotate after any leak

If `.env` or `bot_data.db` ever made it into git history (or was shared
outside the deployment environment), rotate **all** of these:

| Secret                       | Where to rotate                                                                 |
|------------------------------|---------------------------------------------------------------------------------|
| `TELEGRAM_BOT_TOKEN`         | @BotFather → `/revoke` then `/token`                                            |
| `OPENAI_API_KEY`             | platform.openai.com → API keys → revoke + create new                            |
| `SESSION_SECRET`             | Generate new random string; existing web sessions will be invalidated           |
| `CREDENTIALS_ENCRYPTION_KEY` | Generate new Fernet key. **Re-encrypt or wipe existing IntegrationAccount rows** — see below |
| `WHATSAPP_APP_SECRET`        | Meta Developer Console → WhatsApp → App secret → reset                          |
| `WHATSAPP_ACCESS_TOKEN`      | Meta Developer Console → WhatsApp → System user → new token                     |
| `WHATSAPP_VERIFY_TOKEN`      | Pick a new random string and update the webhook URL config in Meta              |
| Gmail / Google Calendar OAuth | Google Cloud Console → OAuth client → reset secret; users re-authorize         |
| Yandex Mail app passwords     | Each user must regenerate the IMAP app password in their Yandex account        |

## Key-separation policy

- `SESSION_SECRET` — signs FastAPI session cookies **only**.
- `CREDENTIALS_ENCRYPTION_KEY` — Fernet key for
  `IntegrationAccount.credentials_encrypted` **only**.

These must be different values. For backwards compatibility, if
`CREDENTIALS_ENCRYPTION_KEY` is unset the code falls back to a key derived
from `SESSION_SECRET` — that path exists so deployments created before the
split keep working, but new deployments MUST set both explicitly. Rotating
`SESSION_SECRET` while still on the fallback will make all stored OAuth
tokens unreadable.

### Migrating to a separate `CREDENTIALS_ENCRYPTION_KEY`

1. Generate a new key:
   `python -c "from cryptography.fernet import Fernet;print(Fernet.generate_key().decode())"`
2. Set it in Replit Secrets as `CREDENTIALS_ENCRYPTION_KEY` (production) and
   in `.env` for local dev.
3. Existing `IntegrationAccount` rows were encrypted with the old
   SESSION_SECRET-derived key. Either:
   - keep both keys present until users reconnect their integrations
     (planned: read-fallback decrypt path), or
   - wipe rows and ask users to re-link Gmail/Calendar/Yandex/WhatsApp.

## Logging policy

Never log:

- access tokens / refresh tokens / authorization headers
- raw email bodies
- raw WhatsApp message text (only metadata: phone, message_id, timestamp)
- OpenAI API keys
- session cookies / session IDs
- full `IntegrationAccount.credentials_encrypted` contents

Use the `services/redaction.py` helper (added in security pass 2) when
serializing anything that may contain user content.
