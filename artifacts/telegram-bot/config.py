import os
from dotenv import load_dotenv

load_dotenv()

TELEGRAM_BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
OPENAI_API_KEY = os.environ["OPENAI_API_KEY"]
OPENAI_MODEL = "gpt-4o-mini"
def _resolve_database_url() -> str:
    raw = os.environ.get("DATABASE_URL", "").strip()
    if not raw:
        return "sqlite+aiosqlite:///./bot_data.db"
    # Replit / Heroku-style URLs use the bare 'postgres://' or 'postgresql://'
    # scheme. Convert to the SQLAlchemy + asyncpg async driver form.
    if raw.startswith("postgres://"):
        raw = "postgresql+asyncpg://" + raw[len("postgres://"):]
    elif raw.startswith("postgresql://") and "+asyncpg" not in raw:
        raw = "postgresql+asyncpg://" + raw[len("postgresql://"):]
    # asyncpg does not accept libpq-style sslmode= query params; strip them.
    if "?" in raw:
        head, sep, query = raw.partition("?")
        kept = [
            kv for kv in query.split("&")
            if kv and not kv.lower().startswith(("sslmode=", "channel_binding="))
        ]
        raw = head + (("?" + "&".join(kept)) if kept else "")
    return raw


DATABASE_URL = _resolve_database_url()
IS_POSTGRES = DATABASE_URL.startswith("postgresql")
NOTIFICATION_INTERVAL_MINUTES = 30
SESSION_SECRET = os.environ.get("SESSION_SECRET", "dev-secret-change-in-prod-please")
# Fernet key for encrypting integration credentials. See services/crypto.py.
# Optional — falls back to SESSION_SECRET-derived key for backwards compat.
CREDENTIALS_ENCRYPTION_KEY = os.environ.get("CREDENTIALS_ENCRYPTION_KEY", "")
WEB_PORT = int(os.environ.get("WEB_PORT", "5000"))

# ─── WhatsApp Business Cloud API ─────────────────────────────────────────────
# Set these in the deployment environment when connecting a real WA number.
WHATSAPP_VERIFY_TOKEN = os.environ.get("WHATSAPP_VERIFY_TOKEN", "")
WHATSAPP_APP_SECRET = os.environ.get("WHATSAPP_APP_SECRET", "")
WHATSAPP_ACCESS_TOKEN = os.environ.get("WHATSAPP_ACCESS_TOKEN", "")
WHATSAPP_PHONE_NUMBER_ID = os.environ.get("WHATSAPP_PHONE_NUMBER_ID", "")
WHATSAPP_DEFAULT_USER_TELEGRAM_ID = os.environ.get("WHATSAPP_DEFAULT_USER_TELEGRAM_ID", "")
