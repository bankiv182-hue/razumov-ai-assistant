import os
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")
os.environ.setdefault("SESSION_SECRET", "x" * 32)

import pytest
from sqlalchemy import select

from database import AsyncSessionLocal
from database.models import (
    Task, AIAction,
    ACTION_CREATE_TASK, ACTION_DRAFT_EMAIL_REPLY, ACTION_LINK_TO_PROJECT,
    ACTION_ARCHIVE_SILENTLY,
    AC_NEEDS_APPROVAL, AC_APPROVED, AC_EXECUTED, AC_REJECTED,
    RISK_HIGH, RISK_LOW,
)
from services.user_service import get_or_create_user
from tests.conftest import make_tg_user
from services.action_center_service import (
    create_action, approve_action, reject_action, execute_action,
    list_pending_actions,
)


async def _user(tg):
    async with AsyncSessionLocal() as s:
        return await get_or_create_user(s, make_tg_user(tg, f"u{tg}"))


async def test_high_risk_requires_approval():
    user = await _user(700_001)
    async with AsyncSessionLocal() as s:
        a = await create_action(
            s, user, action_type=ACTION_DRAFT_EMAIL_REPLY,
            title="Ответить клиенту", confidence=0.95,
        )
        assert a.risk_level == RISK_HIGH
        assert a.requires_approval is True
        assert a.status == AC_NEEDS_APPROVAL


async def test_low_risk_auto_approved():
    user = await _user(700_002)
    async with AsyncSessionLocal() as s:
        a = await create_action(
            s, user, action_type=ACTION_ARCHIVE_SILENTLY,
            title="Архивировать", confidence=0.9,
        )
        assert a.risk_level == RISK_LOW
        assert a.requires_approval is False
        assert a.status == AC_APPROVED


async def test_dedupe_per_inbox_item_and_action_type():
    user = await _user(700_003)
    async with AsyncSessionLocal() as s:
        a1 = await create_action(
            s, user, action_type=ACTION_CREATE_TASK,
            title="Task1", inbox_item_id=12345, confidence=0.7,
        )
        a2 = await create_action(
            s, user, action_type=ACTION_CREATE_TASK,
            title="Task1 v2", inbox_item_id=12345, confidence=0.8,
        )
        assert a1.id == a2.id


async def test_approve_then_execute_create_task():
    user = await _user(700_004)
    async with AsyncSessionLocal() as s:
        a = await create_action(
            s, user, action_type=ACTION_CREATE_TASK,
            title="Подготовить отчёт",
            proposed_payload={"title": "Подготовить отчёт", "priority": "high"},
            confidence=0.7,
        )
        await approve_action(s, a)
        a = await execute_action(s, user, a)
        assert a.status == AC_EXECUTED
        assert a.created_task_id is not None
        task = (await s.execute(select(Task).where(Task.id == a.created_task_id))).scalar_one()
        assert task.title == "Подготовить отчёт"
        assert task.priority == "high"


async def test_reject_marks_rejected():
    user = await _user(700_005)
    async with AsyncSessionLocal() as s:
        a = await create_action(
            s, user, action_type=ACTION_DRAFT_EMAIL_REPLY,
            title="Reply", confidence=0.6,
        )
        a = await reject_action(s, a)
        assert a.status == AC_REJECTED


async def test_list_pending_excludes_executed():
    user = await _user(700_006)
    async with AsyncSessionLocal() as s:
        a = await create_action(
            s, user, action_type=ACTION_ARCHIVE_SILENTLY, title="A",
        )
        await execute_action(s, user, a)
        pending = await list_pending_actions(s, user)
        assert all(p.id != a.id for p in pending)


async def test_high_risk_never_auto_executes_via_low_risk_path():
    user = await _user(700_007)
    async with AsyncSessionLocal() as s:
        a = await create_action(
            s, user, action_type=ACTION_DRAFT_EMAIL_REPLY,
            title="Auto reply", confidence=0.99,
        )
        # Even with very high confidence, status must NOT be AC_APPROVED.
        assert a.status == AC_NEEDS_APPROVAL
