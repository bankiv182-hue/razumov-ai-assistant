"""Shared test fixtures for the operational-HQ test suite.

CRITICAL: we MUST override DATABASE_URL before any `database.*` import,
otherwise tests would talk to the real Postgres (which is also being
hammered by the running web dashboard) and produce flaky failures.
"""
import os

# Force in-memory SQLite for the whole test run.
os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///:memory:"
os.environ.setdefault("SESSION_SECRET", "x" * 32)

import asyncio  # noqa: E402

from database import init_db  # noqa: E402

asyncio.run(init_db())


class _TgUser:
    """Minimal stand-in for aiogram.types.User used by get_or_create_user."""
    def __init__(self, telegram_id: int, username: str | None = None,
                 first_name: str | None = None):
        self.id = telegram_id
        self.username = username
        self.first_name = first_name


def make_tg_user(telegram_id: int, username: str | None = None,
                 first_name: str | None = None) -> _TgUser:
    return _TgUser(telegram_id, username or f"u{telegram_id}", first_name)
