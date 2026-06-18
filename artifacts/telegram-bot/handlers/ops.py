"""Operational HQ handlers: /brief, /actions, /projects, /project <name>.

All user/AI strings are HTML-escaped via `utils.html.h` before going into
Telegram. Inline approve/reject for AIAction uses callbacks `ac:approve:N`
and `ac:reject:N`.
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
from services.action_center_service import (
    list_pending_actions, get_action, approve_action, reject_action,
    execute_action,
)
from services.daily_brief_service import build_daily_brief, build_project_brief
from services.project_service import list_projects, find_project_by_name
from utils.html import h

logger = logging.getLogger(__name__)
router = Router()


def _action_kb(action_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✅ Подтвердить", callback_data=f"ac:approve:{action_id}"),
        InlineKeyboardButton(text="❌ Отклонить", callback_data=f"ac:reject:{action_id}"),
    ]])


def _format_action(a) -> str:
    parts = [
        f"🤖 <b>{h(a.title)}</b>",
        f"Тип: <code>{h(a.action_type)}</code> · риск: {h(a.risk_level)} "
        f"· уверенность: {a.confidence:.2f}",
    ]
    if a.reason_short:
        parts.append(f"<i>{h(a.reason_short)}</i>")
    if a.description:
        parts.append(h(a.description)[:600])
    return "\n".join(parts)


@router.message(Command("brief", "daily_brief"))
async def cmd_brief(message: Message):
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, message.from_user)
        brief = await build_daily_brief(session, user)

    lines = [f"<b>{h(brief.executive_summary)}</b>", ""]

    if brief.urgent_tasks:
        lines.append("📌 <b>Срочное сегодня:</b>")
        for it in brief.urgent_tasks[:5]:
            sub = f" · {h(it.subtitle)}" if it.subtitle else ""
            lines.append(f"• {h(it.title)}{sub}")
        lines.append("")

    if brief.overdue_tasks:
        lines.append("⏰ <b>Просрочено:</b>")
        for it in brief.overdue_tasks[:5]:
            sub = f" · {h(it.subtitle)}" if it.subtitle else ""
            lines.append(f"• {h(it.title)}{sub}")
        lines.append("")

    if brief.important_inbox:
        lines.append("📥 <b>Важное во входящих:</b>")
        for it in brief.important_inbox[:5]:
            lines.append(f"• {h(it.title)} <i>({h(it.subtitle or '')})</i>")
        lines.append("")

    if brief.pending_actions:
        lines.append("🤖 <b>Действия ИИ ждут подтверждения:</b>")
        for it in brief.pending_actions[:5]:
            lines.append(f"• #{it.id} {h(it.title)}")
        lines.append("Команда /actions — разобрать.")
        lines.append("")

    if brief.people_waiting:
        lines.append("💬 <b>Ждут ответа:</b>")
        for it in brief.people_waiting[:5]:
            lines.append(f"• {h(it.subtitle or '—')}: {h(it.title)}")
        lines.append("")

    if brief.new_documents:
        lines.append("📎 <b>Новые документы:</b>")
        for it in brief.new_documents[:5]:
            lines.append(f"• {h(it.title)} <i>({h(it.subtitle or '')})</i>")
        lines.append("")

    if brief.project_updates:
        lines.append("📁 <b>Активные проекты:</b>")
        for it in brief.project_updates[:5]:
            lines.append(f"• {h(it.title)}")
        lines.append("")

    lines.append(f"🤖 {h(brief.silent_ai_summary)}")
    if brief.recommendations:
        lines.append("")
        lines.append("<b>Рекомендации:</b>")
        for r in brief.recommendations[:5]:
            lines.append(f"— {h(r)}")

    await message.answer("\n".join(lines))


@router.message(Command("actions"))
async def cmd_actions(message: Message):
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, message.from_user)
        pending = await list_pending_actions(session, user, limit=10)

    if not pending:
        await message.answer("✅ Нет действий ИИ, ожидающих подтверждения.")
        return

    await message.answer(
        f"<b>🤖 На подтверждении: {len(pending)}</b>\n"
        "Покажу до 10 свежих:"
    )
    for a in pending:
        await message.answer(_format_action(a), reply_markup=_action_kb(a.id))


@router.callback_query(F.data.startswith("ac:"))
async def cb_action(cb: CallbackQuery):
    try:
        _, op, sid = cb.data.split(":", 2)
        action_id = int(sid)
    except Exception:
        await cb.answer("Некорректный запрос", show_alert=True)
        return

    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, cb.from_user)
        a = await get_action(session, user, action_id)
        if not a:
            await cb.answer("Действие не найдено", show_alert=True)
            return

        if op == "approve":
            a = await approve_action(session, a)
            a = await execute_action(session, user, a)
            text = ("✅ Подтверждено и выполнено." if a.status == "executed"
                    else f"⚠️ Не удалось выполнить: {h(a.error or a.status)}")
            await cb.answer("Готово")
        elif op == "reject":
            await reject_action(session, a)
            text = "❌ Отклонено."
            await cb.answer("Отклонено")
        else:
            await cb.answer("Неизвестная операция", show_alert=True)
            return

    if cb.message:
        try:
            await cb.message.edit_reply_markup(reply_markup=None)
            await cb.message.answer(text)
        except Exception:
            pass


@router.message(Command("projects"))
async def cmd_projects(message: Message):
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, message.from_user)
        projects = await list_projects(session, user, include_archived=False, limit=20)

    if not projects:
        await message.answer(
            "📁 Проектов пока нет. Используй веб-дашборд, чтобы создать первый."
        )
        return

    lines = ["<b>📁 Активные проекты:</b>"]
    for p in projects[:20]:
        lines.append(f"• <b>{h(p.name)}</b> — {h(p.status)} · {h(p.priority)}")
    lines.append("")
    lines.append("Подробнее: /project &lt;название&gt;")
    await message.answer("\n".join(lines))


@router.message(Command("project"))
async def cmd_project(message: Message, command: CommandObject):
    name = (command.args or "").strip()
    if not name:
        await message.answer("Использование: /project &lt;название&gt;")
        return
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, message.from_user)
        project = await find_project_by_name(session, user, name)
        if not project:
            await message.answer(
                f"Проект «{h(name)}» не найден. /projects — список."
            )
            return
        brief = await build_project_brief(session, user, project)

    lines = [
        f"<b>📁 Проект: {h(project.name)}</b>",
        f"Статус: {h(project.status)} · приоритет: {h(project.priority)}",
        "",
    ]
    if brief["recent_inbox"]:
        lines.append("<b>Последние входящие:</b>")
        for it in brief["recent_inbox"][:5]:
            lines.append(f"• {h(it['title'])}")
        lines.append("")
    if brief["pending_actions"]:
        lines.append("<b>Действия на подтверждение:</b>")
        for it in brief["pending_actions"][:5]:
            lines.append(f"• {h(it['title'])}")
        lines.append("")
    if brief["documents"]:
        lines.append("<b>Документы:</b>")
        for it in brief["documents"][:5]:
            lines.append(f"• {h(it['title'])} ({h(it.get('subtitle') or '')})")
        lines.append("")
    if brief["people_waiting"]:
        lines.append("<b>Ждут ответа:</b>")
        for it in brief["people_waiting"][:5]:
            lines.append(f"• {h(it['title'])}")
    if (
        not brief["recent_inbox"] and not brief["pending_actions"]
        and not brief["documents"]
    ):
        lines.append("Пока нет данных по проекту.")
    await message.answer("\n".join(lines))
