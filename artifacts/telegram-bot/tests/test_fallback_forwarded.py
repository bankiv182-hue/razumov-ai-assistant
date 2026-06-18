"""Tests for the forwarded-message → task callback.

Focus on idempotency: double-tapping the inline "✅ Создать задачу" button
(or two concurrent callback deliveries) must create exactly one task and link
it once. The atomic conditional UPDATE in `fwd_create_task` is the guard.
"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select

from database import AsyncSessionLocal
from database.models import Task, UnifiedInboxItem
from services.user_service import get_or_create_user
from handlers.fallback import fwd_create_task

from tests.conftest import make_tg_user


def _cq(data: str, tg_user):
    """Minimal CallbackQuery stand-in."""
    message = SimpleNamespace(
        edit_reply_markup=AsyncMock(),
        answer=AsyncMock(),
    )
    return SimpleNamespace(
        data=data,
        from_user=tg_user,
        message=message,
        answer=AsyncMock(),
    )


async def _make_item(tg_user, *, body_text: str) -> int:
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, tg_user)
        item = UnifiedInboxItem(
            user_id=user.id,
            source="telegram",
            source_message_id="100:1",
            body_text=body_text,
        )
        session.add(item)
        await session.commit()
        await session.refresh(item)
        return item.id


async def _count_tasks(tg_user) -> int:
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, tg_user)
        res = await session.execute(select(Task).where(Task.user_id == user.id))
        return len(res.scalars().all())


@pytest.mark.asyncio
async def test_fwd_create_task_creates_one_task():
    tg = make_tg_user(700001)
    item_id = await _make_item(tg, body_text="Позвонить юристу про договор")

    await fwd_create_task(_cq(f"fwd:task:{item_id}", tg))

    assert await _count_tasks(tg) == 1
    async with AsyncSessionLocal() as session:
        item = (await session.execute(
            select(UnifiedInboxItem).where(UnifiedInboxItem.id == item_id)
        )).scalar_one()
        assert item.task_id is not None


@pytest.mark.asyncio
async def test_fwd_create_task_double_press_is_idempotent():
    tg = make_tg_user(700002)
    item_id = await _make_item(tg, body_text="Оплатить счёт до пятницы")

    # Sequential double-tap (the common case).
    await fwd_create_task(_cq(f"fwd:task:{item_id}", tg))
    await fwd_create_task(_cq(f"fwd:task:{item_id}", tg))

    assert await _count_tasks(tg) == 1


@pytest.mark.asyncio
async def test_fwd_create_task_bad_payload_is_handled():
    tg = make_tg_user(700004)
    before = await _count_tasks(tg)
    cq = _cq("fwd:task:not-an-int", tg)
    await fwd_create_task(cq)
    cq.answer.assert_awaited()
    cq.message.answer.assert_not_awaited()
    assert await _count_tasks(tg) == before


@pytest.mark.asyncio
async def test_fwd_create_task_missing_item():
    tg = make_tg_user(700005)
    before = await _count_tasks(tg)
    cq = _cq("fwd:task:999999", tg)
    await fwd_create_task(cq)
    cq.answer.assert_awaited()
    cq.message.answer.assert_not_awaited()
    assert await _count_tasks(tg) == before
