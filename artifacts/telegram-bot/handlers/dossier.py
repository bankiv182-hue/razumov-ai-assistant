"""Dossier handlers: /dossier <name>, /dossiers.

All dynamic strings (contact names, AI summaries, message snippets) are
escaped via ``utils.html.h`` because Telegram HTML mode treats `<`/`>`
as markup. We never auto-execute anything from a dossier — the recommended
next action is shown to the user, not performed.
"""
from __future__ import annotations

import logging

from aiogram import F, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import (
    CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message,
)

from database import AsyncSessionLocal
from services.user_service import get_or_create_user
from services.dossier_service import (
    archive_dossier, find_dossier_by_name, get_dossier, get_dossier_brief,
    list_dossiers, refresh_dossier_internal, update_monitoring_level,
)
from utils.html import h

logger = logging.getLogger(__name__)
router = Router()


def _dossier_kb(dossier_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="🔄 Обновить", callback_data=f"d:refresh:{dossier_id}"),
        InlineKeyboardButton(text="🗄 В архив", callback_data=f"d:archive:{dossier_id}"),
    ]])


def _format_brief(brief: dict) -> str:
    name = brief.get("person_name") or brief.get("company_name") or "Без имени"
    typ = brief.get("dossier_type") or "—"
    importance = brief.get("importance_level") or "—"
    monitoring = brief.get("monitoring_level") or "—"
    lines = [
        f"📇 <b>{h(name)}</b>",
        f"<i>тип: {h(typ)} · важность: {h(importance)} · мониторинг: {h(monitoring)}</i>",
        "",
    ]
    if brief.get("executive_summary"):
        lines.append(f"<b>Кратко:</b> {h(brief['executive_summary'])}")
        lines.append("")
    if brief.get("relationship_summary"):
        lines.append(f"<b>Отношения:</b> {h(brief['relationship_summary'])}")
        lines.append("")
    if brief.get("open_questions_summary"):
        lines.append("<b>Открытые вопросы:</b>")
        lines.append(h(brief["open_questions_summary"]))
        lines.append("")
    if brief.get("last_interaction_summary"):
        lines.append("<b>Последние касания:</b>")
        lines.append(h(brief["last_interaction_summary"]))
        lines.append("")
    if brief.get("recommended_next_action"):
        lines.append(f"➡️ <b>Что сделать:</b> {h(brief['recommended_next_action'])}")
        lines.append("")
    events = brief.get("events") or []
    if events:
        lines.append(f"<b>События ({len(events)}):</b>")
        for e in events[:5]:
            when = (e.get("occurred_at") or "")[:16].replace("T", " ")
            lines.append(
                f"• [{h(when)}] {h(e.get('event_type') or '')} — {h(e.get('title') or '')}"
            )
    return "\n".join(lines)


@router.message(Command("dossiers"))
async def cmd_dossiers(message: Message):
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, message.from_user)
        items = await list_dossiers(session, user, limit=20)
    if not items:
        await message.answer(
            "📇 Досье пока пусто.\n"
            "Используй <code>/dossier ИмяФамилия</code> или <code>/dossier Компания</code>, "
            "чтобы создать карточку. Я соберу управленческую выжимку из уже имеющихся "
            "сообщений, задач и документов — без копирования всей переписки.",
            parse_mode="HTML",
        )
        return
    lines = ["📇 <b>Твои досье</b> (последние 20):\n"]
    for d in items:
        name = d.person_name or d.company_name or "Без имени"
        lines.append(
            f"• <b>{h(name)}</b> — {h(d.dossier_type)} · "
            f"важность: {h(d.importance_level)}"
        )
    await message.answer("\n".join(lines), parse_mode="HTML")


@router.message(Command("dossier"))
async def cmd_dossier(message: Message, command: CommandObject):
    query = (command.args or "").strip()
    if not query:
        await message.answer(
            "Использование: <code>/dossier ИмяФамилия</code> или "
            "<code>/dossier Название компании</code>.",
            parse_mode="HTML",
        )
        return

    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, message.from_user)
        dossier = await find_dossier_by_name(session, user, query)
        if dossier is None:
            await message.answer(
                f"📇 Не нашёл досье по запросу <b>{h(query)}</b>.\n"
                "Возможно, контакт ещё не зафиксирован во входящих. "
                "Создай контакт через веб-дашборд или дождись первого сообщения.",
                parse_mode="HTML",
            )
            return
        await refresh_dossier_internal(session, user, dossier)
        brief = await get_dossier_brief(session, user, dossier)

    await message.answer(
        _format_brief(brief),
        parse_mode="HTML",
        reply_markup=_dossier_kb(brief["id"]),
        disable_web_page_preview=True,
    )


@router.callback_query(F.data.startswith("d:"))
async def cb_dossier_action(callback: CallbackQuery):
    try:
        _, action, sid = (callback.data or "").split(":")
        dossier_id = int(sid)
    except Exception:
        await callback.answer("Неверный callback", show_alert=True)
        return

    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, callback.from_user)
        dossier = await get_dossier(session, user, dossier_id)
        if dossier is None:
            await callback.answer("Досье не найдено", show_alert=True)
            return

        if action == "refresh":
            await refresh_dossier_internal(session, user, dossier)
            brief = await get_dossier_brief(session, user, dossier)
            await callback.answer("🔄 Обновлено")
            if callback.message:
                try:
                    await callback.message.edit_text(
                        _format_brief(brief),
                        parse_mode="HTML",
                        reply_markup=_dossier_kb(dossier.id),
                        disable_web_page_preview=True,
                    )
                except Exception:
                    pass
        elif action == "archive":
            await archive_dossier(session, dossier)
            await callback.answer("🗄 В архив")
            if callback.message:
                try:
                    await callback.message.edit_reply_markup(reply_markup=None)
                except Exception:
                    pass
        else:
            await callback.answer("Неизвестное действие")
