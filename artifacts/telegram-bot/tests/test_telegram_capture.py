"""Tests for Telegram-as-an-input-source.

Covers the routing decision, the idempotent capture into UnifiedInboxItem,
and HTML escaping for sender names that include Telegram-breaking chars.
"""
from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

import pytest

from database import AsyncSessionLocal
from database.models import (
    INBOX_REQUIRES_ACTION, INBOX_STATUS_TRIAGED, UnifiedInboxItem,
)
from services.user_service import get_or_create_user
from services.telegram_inbox_service import (
    capture_message, decide_capture, get_settings, update_settings,
)
from sqlalchemy import select

from tests.conftest import make_tg_user
from utils.html import h


# ─── helpers ────────────────────────────────────────────────────────────────


def _msg(
    *,
    chat_id: int = 100,
    chat_type: str = "private",
    message_id: int = 1,
    text: str = "",
    from_id: int = 42,
    from_username: str | None = "alice",
    from_name: str | None = "Alice",
    forwarded: bool = False,
    forward_name: str | None = None,
    document: dict | None = None,
):
    chat = SimpleNamespace(id=chat_id, type=chat_type)
    sender = SimpleNamespace(
        id=from_id, username=from_username,
        first_name=from_name, full_name=from_name,
    )
    forward_origin = None
    if forwarded:
        forward_origin = SimpleNamespace(
            sender_user=SimpleNamespace(
                full_name=forward_name or "Original Sender",
                first_name=forward_name or "Original",
            ),
            sender_chat=None,
            chat=None,
        )
    doc = None
    if document:
        doc = SimpleNamespace(
            file_name=document.get("name"),
            mime_type=document.get("mime"),
        )
    return SimpleNamespace(
        chat=chat,
        from_user=sender,
        message_id=message_id,
        text=text,
        caption=None,
        date=datetime.utcnow(),
        forward_origin=forward_origin,
        forward_from=None,
        forward_from_chat=None,
        forward_sender_name=None,
        document=doc,
        photo=None,
        voice=None,
        audio=None,
        video=None,
        entities=None,
        caption_entities=None,
    )


# ─── decision ──────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_decision_private_text_creates_task():
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, make_tg_user(1001))
        d = await decide_capture(
            session, user,
            chat_type="private", is_forwarded=False,
            is_bot_mentioned=False, is_reply_to_bot=False, is_command=False,
        )
    assert d.create_task is True
    assert d.capture is False


@pytest.mark.asyncio
async def test_decision_private_forward_captures_no_task():
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, make_tg_user(1002))
        d = await decide_capture(
            session, user,
            chat_type="private", is_forwarded=True,
            is_bot_mentioned=False, is_reply_to_bot=False, is_command=False,
        )
    assert d.capture is True
    assert d.create_task is False
    assert d.reason == "forwarded"


@pytest.mark.asyncio
async def test_decision_group_no_mention_ignored():
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, make_tg_user(1003))
        d = await decide_capture(
            session, user,
            chat_type="supergroup", is_forwarded=False,
            is_bot_mentioned=False, is_reply_to_bot=False, is_command=False,
        )
    assert d.capture is False
    assert d.create_task is False
    assert d.reason == "group_no_mention"


@pytest.mark.asyncio
async def test_decision_group_with_mention_captures():
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, make_tg_user(1004))
        d = await decide_capture(
            session, user,
            chat_type="group", is_forwarded=False,
            is_bot_mentioned=True, is_reply_to_bot=False, is_command=False,
        )
    assert d.capture is True
    assert d.create_task is False
    assert d.reason == "group_mention"


@pytest.mark.asyncio
async def test_decision_master_kill_switch_keeps_legacy_task_creation():
    """capture_enabled=False disables INBOX mirror only; legacy private
    text → task still works (controlled by capture_private_messages)."""
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, make_tg_user(1005))
        await update_settings(session, user, capture_enabled=False)
        d_priv = await decide_capture(
            session, user,
            chat_type="private", is_forwarded=False,
            is_bot_mentioned=False, is_reply_to_bot=False, is_command=False,
        )
        d_fwd = await decide_capture(
            session, user,
            chat_type="private", is_forwarded=True,
            is_bot_mentioned=False, is_reply_to_bot=False, is_command=False,
        )
        d_grp = await decide_capture(
            session, user,
            chat_type="supergroup", is_forwarded=False,
            is_bot_mentioned=True, is_reply_to_bot=False, is_command=False,
        )
    # Legacy task creation still works even with capture_enabled=False.
    assert d_priv.create_task is True
    assert d_priv.capture is False
    # Forwarded inbox mirror is gated on capture_enabled.
    assert d_fwd.capture is False
    assert d_fwd.create_task is False
    # Group mention capture also gated on capture_enabled.
    assert d_grp.capture is False
    assert d_grp.create_task is False


@pytest.mark.asyncio
async def test_decision_private_text_disabled_blocks_task():
    """capture_private_messages=False is the toggle for legacy task creation."""
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, make_tg_user(1007))
        await update_settings(session, user, capture_private_messages=False)
        d = await decide_capture(
            session, user,
            chat_type="private", is_forwarded=False,
            is_bot_mentioned=False, is_reply_to_bot=False, is_command=False,
        )
    assert d.create_task is False
    assert d.capture is False
    assert d.reason == "private_disabled"


@pytest.mark.asyncio
async def test_decision_channel_always_ignored():
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, make_tg_user(1006))
        d = await decide_capture(
            session, user,
            chat_type="channel", is_forwarded=True,
            is_bot_mentioned=True, is_reply_to_bot=True, is_command=True,
        )
    assert d.capture is False
    assert d.create_task is False


# ─── capture ───────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_capture_forward_creates_inbox_item():
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, make_tg_user(2001))
        msg = _msg(
            chat_id=200, message_id=10,
            text="Пожалуйста, согласуй договор до завтра",
            forwarded=True, forward_name="Boris",
        )
        item = await capture_message(session, user, message=msg, is_forwarded=True)

    assert item is not None
    assert item.source == "telegram"
    assert item.source_message_id == "200:10"
    assert item.category == INBOX_REQUIRES_ACTION
    assert item.status == INBOX_STATUS_TRIAGED
    assert item.sender_name == "Boris"


@pytest.mark.asyncio
async def test_capture_idempotent_dedup():
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, make_tg_user(2002))
        msg = _msg(chat_id=300, message_id=5, text="hello", forwarded=True)
        a = await capture_message(session, user, message=msg, is_forwarded=True)
        b = await capture_message(session, user, message=msg, is_forwarded=True)

    assert a is not None and b is not None
    assert a.id == b.id

    async with AsyncSessionLocal() as session:
        rows = (await session.execute(
            select(UnifiedInboxItem).where(
                UnifiedInboxItem.source == "telegram",
                UnifiedInboxItem.source_message_id == "300:5",
            )
        )).scalars().all()
    assert len(rows) == 1


@pytest.mark.asyncio
async def test_capture_attachment_marks_action():
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, make_tg_user(2003))
        msg = _msg(
            chat_id=400, message_id=7, text="",
            forwarded=True,
            document={"name": "contract.pdf", "mime": "application/pdf"},
        )
        item = await capture_message(session, user, message=msg, is_forwarded=True)
    assert item.has_attachments is True
    assert item.category == INBOX_REQUIRES_ACTION
    assert "contract.pdf" in (item.attachment_names_json or "")


# ─── HTML escaping regression ──────────────────────────────────────────────


@pytest.mark.asyncio
async def test_capture_html_in_sender_is_safe_to_render():
    """Sender / body coming from Telegram can contain '<', '>', '&'.
    They are stored verbatim — the rendering layer must escape them via h().
    """
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, make_tg_user(2004))
        msg = _msg(
            chat_id=500, message_id=11,
            text="<script>alert(1)</script> срочно отправь",
            forwarded=True, forward_name="<b>Mallory</b> & Co",
        )
        item = await capture_message(session, user, message=msg, is_forwarded=True)

    rendered_sender = h(item.sender_name)
    rendered_body = h(item.body_snippet)
    assert "<b>" not in rendered_sender
    assert "&lt;b&gt;" in rendered_sender
    assert "&amp;" in rendered_sender
    assert "<script>" not in rendered_body
    assert "&lt;script&gt;" in rendered_body
