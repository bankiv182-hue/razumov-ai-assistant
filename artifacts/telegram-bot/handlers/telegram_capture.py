"""Telegram capture commands: /tg_capture_on /off /status /tg_inbox /tg_review.

These commands let the user steer the Telegram-as-an-input-source
behaviour. None of them ever sends a reply or deletes anything on the
user's behalf — at most they create ``UnifiedInboxItem`` rows for review.
"""
from __future__ import annotations

import logging

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import (
    CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message,
)

from database import AsyncSessionLocal
from database.models import (
    INBOX_REQUIRES_ACTION, INBOX_AI_HANDLE,
    INBOX_STATUS_PROCESSED, INBOX_STATUS_IGNORED,
)
from services.user_service import get_or_create_user
from services.unified_inbox_service import (
    list_inbox, get_inbox_item, mark_processed,
)
from services.telegram_inbox_service import get_settings, update_settings
from utils.html import h

logger = logging.getLogger(__name__)
router = Router()


def _bool(v: bool) -> str:
    return "✅ вкл" if v else "❌ выкл"


@router.message(Command("tg_capture_on"))
async def cmd_capture_on(message: Message):
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, message.from_user)
        await update_settings(session, user, capture_enabled=True)
    await message.answer(
        "✅ Сбор Telegram-сообщений <b>включён</b>.\n"
        "Пересланные сообщения и упоминания в группах попадут в "
        "<code>/tg_inbox</code>. Я ничего не отвечаю и не удаляю без твоего "
        "подтверждения.",
        parse_mode="HTML",
    )


@router.message(Command("tg_capture_off"))
async def cmd_capture_off(message: Message):
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, message.from_user)
        await update_settings(session, user, capture_enabled=False)
    await message.answer(
        "❌ Сбор Telegram-сообщений <b>выключен</b>: пересланные сообщения "
        "и упоминания в группах больше не попадают в <code>/tg_inbox</code>.\n\n"
        "Обычный текст в личке по-прежнему создаёт задачу через AI-парсер — "
        "это управляется отдельно (см. <code>/tg_capture_status</code>).",
        parse_mode="HTML",
    )


@router.message(Command("tg_capture_status"))
async def cmd_capture_status(message: Message):
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, message.from_user)
        s = await get_settings(session, user)
    text = (
        "📡 <b>Сбор Telegram-сообщений</b>\n\n"
        f"• Главный переключатель: {_bool(s.capture_enabled)}\n"
        f"• Пересланные → входящие: {_bool(s.capture_forwarded_messages)}\n"
        f"• Личка (текст → задача): {_bool(s.capture_private_messages)}\n"
        f"• В группах только при упоминании: {_bool(s.capture_group_mentions)}\n\n"
        "Команды: <code>/tg_capture_on</code>, <code>/tg_capture_off</code>, "
        "<code>/tg_inbox</code>, <code>/tg_review</code>."
    )
    await message.answer(text, parse_mode="HTML")


def _format_item_line(item) -> str:
    sender = h(item.sender_name or item.sender_external_id or "—")
    snippet = h((item.body_snippet or "").strip()[:160])
    badge = "📥" if item.category == INBOX_REQUIRES_ACTION else (
        "🤖" if item.category == INBOX_AI_HANDLE else "💬"
    )
    return f"{badge} <b>{sender}</b>\n  <i>{snippet}</i>"


@router.message(Command("tg_inbox"))
async def cmd_tg_inbox(message: Message):
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, message.from_user)
        items = await list_inbox(session, user, limit=20)
        items = [i for i in items if i.source == "telegram"][:10]

    if not items:
        await message.answer(
            "📭 В Telegram-входящих пусто. Перешли мне сообщение, чтобы оно "
            "появилось здесь."
        )
        return

    lines = ["📥 <b>Telegram-входящие</b> (последние 10):\n"]
    for it in items:
        lines.append(_format_item_line(it))
    await message.answer("\n\n".join(lines), parse_mode="HTML")


def _review_kb(item_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✅ Готово", callback_data=f"tgr:done:{item_id}"),
        InlineKeyboardButton(text="🚫 Игнор", callback_data=f"tgr:skip:{item_id}"),
    ]])


@router.message(Command("tg_review"))
async def cmd_tg_review(message: Message):
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, message.from_user)
        items = await list_inbox(session, user, only_important=True, limit=20)
        items = [i for i in items if i.source == "telegram"][:5]

    if not items:
        await message.answer(
            "✅ Нечего разбирать. Все важные Telegram-сообщения обработаны."
        )
        return

    await message.answer(
        f"📋 <b>Telegram: на разбор ({len(items)}):</b>", parse_mode="HTML",
    )
    for it in items:
        await message.answer(
            _format_item_line(it), parse_mode="HTML",
            reply_markup=_review_kb(it.id),
        )


@router.callback_query(F.data.startswith("tgr:"))
async def cb_tg_review_action(callback: CallbackQuery):
    try:
        _, action, sid = (callback.data or "").split(":")
        item_id = int(sid)
    except Exception:
        await callback.answer("Неверный callback", show_alert=True)
        return

    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, callback.from_user)
        item = await get_inbox_item(session, user, item_id)
        if item is None:
            await callback.answer("Не найдено", show_alert=True)
            return
        if action == "done":
            await mark_processed(session, item)
            await callback.answer("✅ Помечено как готово")
        elif action == "skip":
            item.status = INBOX_STATUS_IGNORED
            await session.commit()
            await callback.answer("🚫 Проигнорировано")
        else:
            await callback.answer("Неизвестное действие")
            return

    if callback.message:
        try:
            await callback.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass
