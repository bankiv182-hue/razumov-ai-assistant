import os
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")
os.environ.setdefault("SESSION_SECRET", "x" * 32)

import pytest

from database import AsyncSessionLocal
from services.user_service import get_or_create_user
from tests.conftest import make_tg_user
from services.project_service import (
    create_project, find_project_by_name, suggest_project_for_inbox_item,
    AUTO_LINK_THRESHOLD, NEEDS_APPROVAL_THRESHOLD,
)


async def _user(tg_id):
    async with AsyncSessionLocal() as s:
        return await get_or_create_user(s, make_tg_user(tg_id, f"u{tg_id}"))


async def test_create_and_find():
    user = await _user(800_001)
    async with AsyncSessionLocal() as s:
        p = await create_project(s, user, name="Atlas", aliases=["проект Atlas", "ATL"])
        found = await find_project_by_name(s, user, "atlas")
        assert found and found.id == p.id
        found2 = await find_project_by_name(s, user, "ATL")
        assert found2 and found2.id == p.id


async def test_linker_word_boundary_match():
    user = await _user(800_002)
    async with AsyncSessionLocal() as s:
        await create_project(s, user, name="Phoenix", aliases=["феникс"])
        link = await suggest_project_for_inbox_item(
            s, user, subject="Обновление по проекту Phoenix",
            body="План на следующую неделю",
        )
        assert link.project_id is not None
        assert link.confidence >= AUTO_LINK_THRESHOLD
        assert link.should_link is True


async def test_linker_no_match():
    user = await _user(800_003)
    async with AsyncSessionLocal() as s:
        await create_project(s, user, name="Mercury")
        link = await suggest_project_for_inbox_item(
            s, user, subject="Hello", body="Random text",
        )
        assert link.project_id is None
        assert link.confidence < NEEDS_APPROVAL_THRESHOLD
        assert link.should_link is False


async def test_linker_substring_only_lower_confidence():
    user = await _user(800_004)
    async with AsyncSessionLocal() as s:
        await create_project(s, user, name="alpha")
        # 'alpha' inside 'alphabetic' — substring match only.
        link = await suggest_project_for_inbox_item(
            s, user, subject="alphabetic ordering",
            body="ничего конкретного",
        )
        assert link.confidence < AUTO_LINK_THRESHOLD
        assert link.should_link is False
