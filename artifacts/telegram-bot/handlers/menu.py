"""Unified `/menu` command — opens the grouped command keyboard.

Also implements the inline-button callbacks that don't already have a handler
in their feature module (notes, inbox, senders, workspace, web, help, noop).
"""
from __future__ import annotations

import secrets
from datetime import datetime, timedelta
from html import escape

from aiogram import Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message,
)
from sqlalchemy import select

from database import AsyncSessionLocal
from database.models import (
    LoginToken,
    RULE_IGNORED,
    RULE_IMPORTANT,
    SUGG_NEEDS_CONFIRM,
    User,
)
from services import get_or_create_user
from services.note_service import list_notes
from services.sender_rules_service import list_rules
from services.suggestion_service import list_suggestions
from services.workspace_service import list_user_workspaces
from utils import main_menu_keyboard, back_to_menu_keyboard

# Reuse formatters from feature handlers
from handlers.notes import _format_note, NoteStates
from handlers.inbox import _format as _format_suggestion, _kb as _suggestion_kb

router = Router()


_ROLE_LABELS = {
    "owner": "Владелец",
    "assistant": "Ассистент",
    "member": "Участник",
    "viewer": "Наблюдатель",
}


# ── /menu and main_menu ───────────────────────────────────────────────────────

@router.message(Command("menu"))
async def cmd_menu(message: Message):
    await message.answer(
        "🏠 <b>Меню команд</b>\n\nВыберите раздел:",
        reply_markup=main_menu_keyboard(),
        parse_mode="HTML",
    )


@router.callback_query(lambda c: c.data == "noop")
async def cb_noop(callback: CallbackQuery):
    # Section dividers — just dismiss the loading spinner
    await callback.answer()


# ── Notes ─────────────────────────────────────────────────────────────────────

@router.callback_query(lambda c: c.data == "menu_notes")
async def cb_notes(callback: CallbackQuery):
    await callback.answer()
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, callback.from_user)
        items = await list_notes(session, user, limit=10)
    if not items:
        await callback.message.answer(
            "📭 Заметок пока нет. Нажмите «➕ Новая» в меню или отправьте /note <текст>.",
            reply_markup=back_to_menu_keyboard(),
        )
        return
    await callback.message.answer(
        f"📚 Последние заметки ({len(items)}):", parse_mode="HTML"
    )
    for n in items:
        await callback.message.answer(_format_note(n), parse_mode="HTML")
    await callback.message.answer("⬇️", reply_markup=back_to_menu_keyboard())


@router.callback_query(lambda c: c.data == "menu_note_add")
async def cb_note_add(callback: CallbackQuery, state: FSMContext):
    await state.set_state(NoteStates.awaiting_text)
    await callback.answer()
    await callback.message.answer(
        "✏️ Пришлите текст заметки следующим сообщением. AI структурирует и сохранит.",
        reply_markup=back_to_menu_keyboard(),
    )


@router.callback_query(lambda c: c.data == "menu_find_note")
async def cb_find_note(callback: CallbackQuery, state: FSMContext):
    await state.set_state(NoteStates.awaiting_query)
    await callback.answer()
    await callback.message.answer(
        "🔍 Что искать в заметках? Пришлите запрос следующим сообщением.",
        reply_markup=back_to_menu_keyboard(),
    )


# ── Inbox / Review ────────────────────────────────────────────────────────────

@router.callback_query(lambda c: c.data == "menu_inbox")
async def cb_inbox(callback: CallbackQuery):
    await callback.answer()
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, callback.from_user)
        items = await list_suggestions(session, user, limit=20)
    if not items:
        await callback.message.answer(
            "📭 Входящих от AI пока нет.\nПодключите Gmail/Yandex/Calendar в web-дашборде (кнопка «🌐 Web-дашборд»).",
            reply_markup=back_to_menu_keyboard(),
        )
        return
    counts: dict[str, int] = {}
    for s in items:
        counts[s.status] = counts.get(s.status, 0) + 1
    await callback.message.answer(
        f"📥 <b>Входящие</b>\n\n"
        f"⏳ Ждут подтверждения: <b>{counts.get('needs_confirmation', 0)}</b>\n"
        f"💭 На рассмотрении: <b>{counts.get('suggested_by_ai', 0)}</b>\n"
        f"✅ Создано задач: <b>{counts.get('created', 0)}</b>\n"
        f"❌ Отклонено: <b>{counts.get('rejected', 0)}</b>\n\n"
        f"Нажмите «📋 На подтверждение» в меню, чтобы обработать.",
        parse_mode="HTML",
        reply_markup=back_to_menu_keyboard(),
    )


@router.callback_query(lambda c: c.data == "menu_review")
async def cb_review(callback: CallbackQuery):
    await callback.answer()
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, callback.from_user)
        items = await list_suggestions(
            session, user, status=SUGG_NEEDS_CONFIRM, limit=10
        )
    if not items:
        await callback.message.answer(
            "✨ Нечего подтверждать. Все входящие обработаны.",
            reply_markup=back_to_menu_keyboard(),
        )
        return
    await callback.message.answer(
        f"📋 На подтверждение: <b>{len(items)}</b>", parse_mode="HTML"
    )
    for s in items:
        await callback.message.answer(
            _format_suggestion(s),
            reply_markup=_suggestion_kb(s.id, s.sender_email),
            parse_mode="HTML",
        )


# ── Sender rules ──────────────────────────────────────────────────────────────

def _format_rules(rules) -> str:
    if not rules:
        return "—"
    return "\n".join(
        f"{'⭐' if r.rule_type == RULE_IMPORTANT else '🚫'} <code>{r.sender_email}</code>"
        for r in rules
    )


@router.callback_query(lambda c: c.data == "menu_imp_senders")
async def cb_imp_senders(callback: CallbackQuery):
    await callback.answer()
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, callback.from_user)
        rules = await list_rules(session, user, rule_type=RULE_IMPORTANT)
    await callback.message.answer(
        f"⭐ <b>Важные отправители</b>\n\n{_format_rules(rules)}\n\n"
        "Добавить: <code>/mark_important user@example.com</code>",
        parse_mode="HTML",
        reply_markup=back_to_menu_keyboard(),
    )


@router.callback_query(lambda c: c.data == "menu_ign_senders")
async def cb_ign_senders(callback: CallbackQuery):
    await callback.answer()
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, callback.from_user)
        rules = await list_rules(session, user, rule_type=RULE_IGNORED)
    await callback.message.answer(
        f"🚫 <b>Игнорируемые отправители</b>\n\n{_format_rules(rules)}\n\n"
        "Добавить: <code>/mark_ignore user@example.com</code>",
        parse_mode="HTML",
        reply_markup=back_to_menu_keyboard(),
    )


@router.callback_query(lambda c: c.data == "menu_all_rules")
async def cb_all_rules(callback: CallbackQuery):
    await callback.answer()
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, callback.from_user)
        rules = await list_rules(session, user)
    await callback.message.answer(
        f"📋 <b>Все правила отправителей</b> ({len(rules)})\n\n{_format_rules(rules)}\n\n"
        "Удалить правило: <code>/unmark_sender user@example.com</code>",
        parse_mode="HTML",
        reply_markup=back_to_menu_keyboard(),
    )


# ── Workspace ─────────────────────────────────────────────────────────────────

@router.callback_query(lambda c: c.data == "menu_workspace")
async def cb_workspace(callback: CallbackQuery):
    await callback.answer()
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, callback.from_user)
        items = await list_user_workspaces(session, user)
    if not items:
        await callback.message.answer(
            "🏠 У вас пока нет рабочих пространств. Откройте Web-дашборд — личное пространство создастся автоматически.",
            reply_markup=back_to_menu_keyboard(),
        )
        return
    lines = ["🏠 <b>Ваши рабочие пространства</b>:"]
    for ws, role in items:
        marker = "👑" if role == "owner" else "•"
        label = _ROLE_LABELS.get(role, role)
        kind = " (личное)" if ws.is_personal else ""
        lines.append(f"{marker} <b>{escape(ws.name)}</b>{kind} — {label}")
    lines.append("")
    lines.append(
        "👥 Чтобы пригласить помощника — Web-дашборд → раздел «Команда».\n"
        "🎟 Принять чужое приглашение — кнопка «Принять приглашение» в меню "
        "или команда <code>/accept_invite ТОКЕН</code>."
    )
    await callback.message.answer(
        "\n".join(lines),
        parse_mode="HTML",
        reply_markup=back_to_menu_keyboard(),
    )


@router.callback_query(lambda c: c.data == "menu_accept_invite")
async def cb_accept_invite(callback: CallbackQuery):
    await callback.answer()
    await callback.message.answer(
        "🎟 Чтобы принять приглашение, отправьте сообщением:\n"
        "<code>/accept_invite ТОКЕН</code>\n\n"
        "Токен выдаётся владельцем пространства в Web-дашборде → раздел «Команда».",
        parse_mode="HTML",
        reply_markup=back_to_menu_keyboard(),
    )


# ── Web dashboard / Help ──────────────────────────────────────────────────────

@router.callback_query(lambda c: c.data == "menu_web")
async def cb_web(callback: CallbackQuery):
    await callback.answer()
    code = f"{secrets.randbelow(1_000_000):06d}"
    expires_at = datetime.utcnow() + timedelta(minutes=10)
    async with AsyncSessionLocal() as session:
        await get_or_create_user(session, callback.from_user)
        token = LoginToken(
            telegram_id=callback.from_user.id,
            code=code,
            expires_at=expires_at,
            used=False,
        )
        session.add(token)
        await session.commit()
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text="🌐 Открыть дашборд",
            url="https://a-razumov-assist.replit.app/dashboard/login",
        )],
        [InlineKeyboardButton(text="🏠 Меню", callback_data="main_menu")],
    ])
    await callback.message.answer(
        f"🌐 <b>Вход в Web-дашборд</b>\n\n"
        f"Telegram ID: <code>{callback.from_user.id}</code>\n"
        f"Одноразовый код: <code>{code}</code>\n\n"
        f"Код действителен 10 минут. Нажмите кнопку — откроется страница входа, "
        f"введите ID и код.",
        parse_mode="HTML",
        reply_markup=kb,
    )


@router.callback_query(lambda c: c.data == "menu_help")
async def cb_help(callback: CallbackQuery):
    await callback.answer()
    await callback.message.answer(
        "ℹ️ <b>Помощь</b>\n\n"
        "Полная инструкция по разделам — в Web-дашборде на странице «Инструкция» "
        "(нажмите «🌐 Web-дашборд» в меню для входа).\n\n"
        "Краткая шпаргалка:\n"
        "• <code>/menu</code> — открыть это меню\n"
        "• <code>/add текст</code> — быстро добавить задачу (AI разберёт)\n"
        "• <code>/note текст</code> — сохранить заметку\n"
        "• <code>/find_note запрос</code> — поиск по смыслу\n"
        "• <code>/director</code> — что делать прямо сейчас\n"
        "• <code>/web</code> — код для входа в дашборд",
        parse_mode="HTML",
        reply_markup=back_to_menu_keyboard(),
    )
