import os
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")
os.environ.setdefault("SESSION_SECRET", "x" * 32)

from datetime import datetime

import pytest

from database import AsyncSessionLocal
from database.models import (
    ExternalMessage, IntegrationAccount,
    INBOX_REQUIRES_ACTION, INBOX_STATUS_TRIAGED,
    INBOX_STATUS_PROCESSED, TRIAGE_IMPORTANT_TASK, PROVIDER_GMAIL,
)
from services.user_service import get_or_create_user
from tests.conftest import make_tg_user
from services.unified_inbox_service import (
    create_or_update_from_email, create_or_update_from_telegram,
    list_inbox, mark_processed,
)


async def _user(tg):
    async with AsyncSessionLocal() as s:
        return await get_or_create_user(s, make_tg_user(tg, f"u{tg}"))


async def _mk_account(s, user_id) -> IntegrationAccount:
    acc = IntegrationAccount(
        user_id=user_id, provider=PROVIDER_GMAIL,
        account_email=f"u{user_id}@example.com", credentials_enc=b"",
    )
    s.add(acc); await s.commit(); await s.refresh(acc)
    return acc


def _mk_em(user_id, account_id, ext_id="ext-1"):
    return ExternalMessage(
        user_id=user_id,
        integration_account_id=account_id,
        source="email",
        kind="email",
        external_id=ext_id,
        sender_name="Иван Петров",
        sender_email="ivan@example.com",
        subject_or_title="Срочно: подписать договор",
        snippet="Привет, посмотри пожалуйста договор",
        body_text="Привет, посмотри пожалуйста договор. Ждём подписи.",
        received_at=datetime.utcnow(),
        triage_category=TRIAGE_IMPORTANT_TASK,
        triage_importance=80,
        triage_confidence=0.9,
        triage_reasoning="Important contract",
    )


async def test_mirror_from_email_creates_inbox():
    user = await _user(600_001)
    async with AsyncSessionLocal() as s:
        acc = await _mk_account(s, user.id)
        em = _mk_em(user.id, acc.id)
        s.add(em)
        await s.commit()
        await s.refresh(em)
        item = await create_or_update_from_email(s, user, em)
        assert item.id is not None
        assert item.category == INBOX_REQUIRES_ACTION
        assert item.status == INBOX_STATUS_TRIAGED
        assert item.importance_score == 80
        assert item.sender_email == "ivan@example.com"


async def test_mirror_idempotent_on_external_id():
    user = await _user(600_002)
    async with AsyncSessionLocal() as s:
        acc = await _mk_account(s, user.id)
        em = _mk_em(user.id, acc.id, ext_id="ext-dup")
        s.add(em); await s.commit(); await s.refresh(em)
        a = await create_or_update_from_email(s, user, em)
        b = await create_or_update_from_email(s, user, em)
        assert a.id == b.id


async def test_telegram_mirror_and_list_filters():
    user = await _user(600_003)
    async with AsyncSessionLocal() as s:
        item = await create_or_update_from_telegram(
            s, user, external_id="tg-1", text="Привет",
        )
        items = await list_inbox(s, user, limit=10)
        assert any(i.id == item.id for i in items)
        await mark_processed(s, item)
        processed = await list_inbox(s, user, status=INBOX_STATUS_PROCESSED)
        assert any(i.id == item.id for i in processed)


async def test_telegram_mirror_idempotent():
    user = await _user(600_004)
    async with AsyncSessionLocal() as s:
        a = await create_or_update_from_telegram(s, user, external_id="tg-dup", text="x")
        b = await create_or_update_from_telegram(s, user, external_id="tg-dup", text="y")
        assert a.id == b.id
