import os
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")
os.environ.setdefault("SESSION_SECRET", "x" * 32)

from datetime import datetime, timedelta

import pytest

from database import AsyncSessionLocal
from database.models import Task
from services.user_service import get_or_create_user
from tests.conftest import make_tg_user
from services.task_service import create_task
from services.action_center_service import create_action
from services.unified_inbox_service import create_or_update_from_telegram
from services.daily_brief_service import build_daily_brief
from database.models import ACTION_DRAFT_EMAIL_REPLY


async def _user(tg):
    async with AsyncSessionLocal() as s:
        return await get_or_create_user(s, make_tg_user(tg, f"u{tg}"))


async def test_brief_empty_state():
    user = await _user(500_001)
    async with AsyncSessionLocal() as s:
        b = await build_daily_brief(s, user)
        assert b.user_id == user.id
        assert b.urgent_tasks == []
        assert b.recommendations  # always at least one rec
        assert "Доброе утро" in b.executive_summary


async def test_brief_with_overdue_and_pending_action():
    user = await _user(500_002)
    async with AsyncSessionLocal() as s:
        await create_task(
            s, user, title="Сделать отчёт",
            deadline=datetime.utcnow() - timedelta(days=2), priority="high",
        )
        await create_action(
            s, user, action_type=ACTION_DRAFT_EMAIL_REPLY,
            title="Ответить", confidence=0.6,
        )
        b = await build_daily_brief(s, user)
        assert len(b.overdue_tasks) >= 1
        assert len(b.pending_actions) >= 1
        joined = " ".join(b.recommendations)
        assert "просрочен" in joined.lower() or "ждут подтверж" in joined.lower()


async def test_brief_dump_to_dict_round_trip():
    user = await _user(500_003)
    async with AsyncSessionLocal() as s:
        await create_or_update_from_telegram(
            s, user, external_id="tg-brief-1", text="hi",
        )
        b = await build_daily_brief(s, user)
        d = b.model_dump(mode="json")
        assert d["user_id"] == user.id
        assert "executive_summary" in d
        assert isinstance(d["recommendations"], list)
