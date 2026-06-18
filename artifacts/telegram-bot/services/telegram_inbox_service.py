"""Telegram-as-an-input-source service.

Telegram messages can become input for the assistant in three modes:

1. **Private text** — the legacy behaviour: the user writes a free-form
   line and we create a task via the AI parser. Toggleable, ON by default.
2. **Forwarded into private chat** — the user forwards something to the
   bot ("read this for me"). We do NOT create a task automatically: we
   mirror the forward into ``UnifiedInboxItem(source='telegram')`` and
   route through the existing AI triage to decide.
3. **Group mention / reply / command** — in groups we never read the
   whole conversation; only when the bot is explicitly addressed. The
   message is captured into the unified inbox just like a forward.

There is no MTProto, no userbot, and no auto-execution of any reply or
delete from these messages. Drafts are kept as ``AISuggestion`` rows for
the user to confirm.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from database.models import (
    TelegramCaptureSettings, UnifiedInboxItem, User,
    INBOX_STATUS_NEW, INBOX_STATUS_TRIAGED, INBOX_REQUIRES_ACTION,
    INBOX_AI_HANDLE, INBOX_INFORMATION, INBOX_UNKNOWN,
    VIS_PRIVATE,
)
from services.unified_inbox_service import create_or_update_from_telegram

logger = logging.getLogger(__name__)


# ─── Settings ────────────────────────────────────────────────────────────────


async def get_settings(session: AsyncSession, user: User) -> TelegramCaptureSettings:
    res = await session.execute(
        select(TelegramCaptureSettings).where(TelegramCaptureSettings.user_id == user.id)
    )
    s = res.scalar_one_or_none()
    if s is None:
        s = TelegramCaptureSettings(user_id=user.id)
        session.add(s)
        await session.commit()
        await session.refresh(s)
    return s


async def update_settings(session: AsyncSession, user: User, **fields: Any) -> TelegramCaptureSettings:
    s = await get_settings(session, user)
    allowed = {
        "capture_enabled", "capture_forwarded_messages",
        "capture_private_messages", "capture_group_mentions",
    }
    for k, v in fields.items():
        if k in allowed:
            setattr(s, k, bool(v))
    await session.commit()
    await session.refresh(s)
    return s


def _chat_ids(s: TelegramCaptureSettings) -> list[int]:
    if not s.capture_group_all_chat_ids_json:
        return []
    try:
        v = json.loads(s.capture_group_all_chat_ids_json)
        return [int(x) for x in v] if isinstance(v, list) else []
    except Exception:
        return []


async def add_capture_all_chat(session: AsyncSession, user: User, chat_id: int) -> TelegramCaptureSettings:
    s = await get_settings(session, user)
    ids = _chat_ids(s)
    if chat_id not in ids:
        ids.append(int(chat_id))
        s.capture_group_all_chat_ids_json = json.dumps(ids)
        await session.commit()
        await session.refresh(s)
    return s


async def remove_capture_all_chat(session: AsyncSession, user: User, chat_id: int) -> TelegramCaptureSettings:
    s = await get_settings(session, user)
    ids = [c for c in _chat_ids(s) if c != int(chat_id)]
    s.capture_group_all_chat_ids_json = json.dumps(ids) if ids else None
    await session.commit()
    await session.refresh(s)
    return s


async def is_chat_full_capture(session: AsyncSession, user: User, chat_id: int) -> bool:
    s = await get_settings(session, user)
    return int(chat_id) in _chat_ids(s)


# ─── Capture routing decision ────────────────────────────────────────────────


@dataclass(frozen=True)
class CaptureDecision:
    """Outcome of evaluating an incoming Telegram message."""
    capture: bool
    create_task: bool
    reason: str  # short, machine-readable label


async def decide_capture(
    session: AsyncSession,
    user: User,
    *,
    chat_type: str,
    is_forwarded: bool,
    is_bot_mentioned: bool,
    is_reply_to_bot: bool,
    is_command: bool,
) -> CaptureDecision:
    """Pure decision function — does NOT touch Telegram or the message itself.

    Rules:
    - Master kill-switch: ``capture_enabled=False`` → never capture, never
      create a task.
    - Forwarded message → capture as inbox (no task), if forwards allowed.
      Always wins over the legacy "private text → task" branch.
    - Plain private text → create a task (legacy), if private capture allowed.
    - Group: only when bot is mentioned / replied to / addressed via
      command, OR the user opted-in to full-capture for this chat.
    - Channels are ignored entirely (we never auto-process channel posts).
    """
    s = await get_settings(session, user)

    # `capture_enabled` is the kill-switch for the *inbox* mirror only.
    # Legacy private text → task behaviour is governed independently by
    # `capture_private_messages`, so users that turn capture off still get
    # the normal task-creation flow they had before this feature existed.
    inbox_on = bool(s.capture_enabled)

    if chat_type == "channel":
        return CaptureDecision(False, False, "channel_ignored")

    if is_forwarded:
        if inbox_on and s.capture_forwarded_messages:
            return CaptureDecision(True, False, "forwarded")
        return CaptureDecision(False, False, "forwards_disabled")

    if chat_type == "private":
        if s.capture_private_messages:
            # Plain private text keeps legacy task-creation behaviour
            # regardless of `capture_enabled`.
            return CaptureDecision(False, True, "private_text")
        return CaptureDecision(False, False, "private_disabled")

    # group / supergroup
    if is_bot_mentioned or is_reply_to_bot or is_command:
        if inbox_on and s.capture_group_mentions:
            return CaptureDecision(True, False, "group_mention")
        return CaptureDecision(False, False, "group_mentions_disabled")

    # Per-chat opt-in for the noisy mode.
    return CaptureDecision(False, False, "group_no_mention")


# ─── Capture (mirror into UnifiedInbox) ──────────────────────────────────────


def _classify(text: str, is_forwarded: bool, has_attachment: bool) -> tuple[str, int]:
    """Cheap deterministic triage — no LLM call.

    Returns (category, importance_score).
    """
    t = (text or "").lower()
    action_kw = (
        "пожалуйста", "срочно", "к завтра", "до завтра", "сделай", "отправь",
        "согласуй", "согласовать", "ответь", "перезвони", "позвони",
        "оплати", "подпиши", "проверь", "напиши", "?",
    )
    info_kw = ("fyi", "к сведению", "к свед", "инфо", "просто инфо")
    if any(k in t for k in info_kw):
        return INBOX_INFORMATION, 30
    if any(k in t for k in action_kw):
        return INBOX_REQUIRES_ACTION, 70 if is_forwarded else 60
    if has_attachment:
        return INBOX_REQUIRES_ACTION, 60
    return INBOX_UNKNOWN, 50


def _attachment_summary(message: Any) -> tuple[bool, list[str], list[str]]:
    """Return (has_attachment, names, mimes) without ever reading bytes."""
    names: list[str] = []
    mimes: list[str] = []
    doc = getattr(message, "document", None)
    if doc is not None:
        names.append(getattr(doc, "file_name", None) or "document")
        mimes.append(getattr(doc, "mime_type", None) or "")
    if getattr(message, "photo", None):
        names.append("photo.jpg")
        mimes.append("image/jpeg")
    voice = getattr(message, "voice", None)
    if voice is not None:
        names.append("voice.ogg")
        mimes.append(getattr(voice, "mime_type", None) or "audio/ogg")
    audio = getattr(message, "audio", None)
    if audio is not None:
        names.append(getattr(audio, "file_name", None) or "audio")
        mimes.append(getattr(audio, "mime_type", None) or "")
    video = getattr(message, "video", None)
    if video is not None:
        names.append(getattr(video, "file_name", None) or "video")
        mimes.append(getattr(video, "mime_type", None) or "")
    return (bool(names), names, mimes)


def _forward_origin_name(message: Any) -> Optional[str]:
    """Best-effort extraction of who originally sent a forwarded message."""
    fo = getattr(message, "forward_origin", None)
    if fo is not None:
        for attr in ("sender_user", "sender_chat", "chat"):
            obj = getattr(fo, attr, None)
            if obj is not None:
                full = getattr(obj, "full_name", None)
                if full:
                    return full
                fn = getattr(obj, "first_name", None) or ""
                ln = getattr(obj, "last_name", None) or ""
                joined = (fn + " " + ln).strip()
                if joined:
                    return joined
                title = getattr(obj, "title", None)
                if title:
                    return title
        sender_user_name = getattr(fo, "sender_user_name", None)
        if sender_user_name:
            return sender_user_name
    # Legacy fallbacks
    fu = getattr(message, "forward_from", None)
    if fu is not None:
        full = getattr(fu, "full_name", None)
        if full:
            return full
    fc = getattr(message, "forward_from_chat", None)
    if fc is not None:
        return getattr(fc, "title", None) or None
    fn = getattr(message, "forward_sender_name", None)
    if fn:
        return fn
    return None


async def capture_message(
    session: AsyncSession,
    user: User,
    *,
    message: Any,
    is_forwarded: bool,
    workspace_id: Optional[int] = None,
) -> Optional[UnifiedInboxItem]:
    """Mirror a Telegram message into UnifiedInboxItem.

    Idempotent on (user_id, source='telegram', source_message_id) where
    source_message_id is ``f"{chat_id}:{message_id}"``. The unique
    constraint on ``unified_inbox_items`` is the source of truth — we
    catch IntegrityError and return the existing row.
    """
    chat = getattr(message, "chat", None)
    chat_id = getattr(chat, "id", None)
    msg_id = getattr(message, "message_id", None)
    if chat_id is None or msg_id is None:
        return None

    extid = f"{chat_id}:{msg_id}"
    text = getattr(message, "text", None) or getattr(message, "caption", None) or ""
    has_att, names, mimes = _attachment_summary(message)

    # Idempotent base item.
    item = await create_or_update_from_telegram(
        session, user,
        external_id=extid,
        text=text,
        received_at=getattr(message, "date", None) or datetime.utcnow(),
        workspace_id=workspace_id,
    )

    # Enrich (only on first creation — afterwards we keep the original
    # category to avoid clobbering user / triage updates).
    if item.status == INBOX_STATUS_NEW and item.category == INBOX_UNKNOWN:
        sender_obj = getattr(message, "from_user", None)
        sender_name = (
            _forward_origin_name(message)
            or (getattr(sender_obj, "full_name", None) if sender_obj else None)
            or (getattr(sender_obj, "first_name", None) if sender_obj else None)
        )
        sender_username = getattr(sender_obj, "username", None) if sender_obj else None

        cat, importance = _classify(text, is_forwarded, has_att)

        item.sender_name = sender_name
        item.sender_external_id = (f"@{sender_username}" if sender_username else None) or (
            str(getattr(sender_obj, "id", "")) if sender_obj else None
        )
        item.thread_id = str(chat_id)
        item.has_attachments = has_att
        if names:
            item.attachment_names_json = json.dumps(names, ensure_ascii=False)
        if mimes:
            item.attachment_mime_types_json = json.dumps(mimes, ensure_ascii=False)
        item.category = cat
        item.importance_score = importance
        item.status = INBOX_STATUS_TRIAGED
        item.triage_reason_short = (
            "forwarded" if is_forwarded else
            ("group_mention" if (getattr(chat, "type", "") in ("group", "supergroup")) else "private")
        )
        await session.commit()
        await session.refresh(item)

    return item
