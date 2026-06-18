"""Telegram bot handlers for multi-user workspaces.

Adds two commands:
- ``/workspace`` — show the user's workspaces, current role, and short usage tips.
- ``/accept_invite <token>`` — accept an invitation issued through the dashboard.
"""
from __future__ import annotations

from html import escape

from aiogram import Router
from aiogram.filters import Command, CommandObject
from aiogram.types import Message
from sqlalchemy import select

from database import AsyncSessionLocal
from database.models import User
from services import get_or_create_user
from services.workspace_service import (
    accept_invitation,
    list_user_workspaces,
)

router = Router()


_ROLE_LABELS = {
    "owner": "Владелец",
    "assistant": "Ассистент",
    "member": "Участник",
    "viewer": "Наблюдатель",
}


@router.message(Command("workspace", "workspaces"))
async def cmd_workspace(message: Message):
    """List rooms the user belongs to and how to invite/accept invites."""
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, message.from_user)
        items = await list_user_workspaces(session, user)

    if not items:
        await message.answer(
            "🏠 У вас пока нет рабочих пространств. Откройте /web и войдите "
            "в дашборд — личное пространство создастся автоматически."
        )
        return

    lines = ["🏠 <b>Ваши рабочие пространства</b>:"]
    for ws, role in items:
        marker = "👑" if role == "owner" else "•"
        label = _ROLE_LABELS.get(role, role)
        kind = " (личное)" if ws.is_personal else ""
        lines.append(
            f"{marker} <b>{escape(ws.name)}</b>{kind} — {label}"
        )

    lines.append("")
    lines.append(
        "👥 Чтобы пригласить помощника, откройте /web → раздел «Команда» → "
        "введите email или Telegram ID и выберите роль. Скопируйте токен и "
        "отправьте получателю."
    )
    lines.append(
        "🎟 Чтобы принять чужое приглашение, отправьте сюда:"
        "\n<code>/accept_invite ТОКЕН</code>"
    )
    await message.answer("\n".join(lines), parse_mode="HTML")


@router.message(Command("accept_invite", "join"))
async def cmd_accept_invite(message: Message, command: CommandObject):
    """Accept a workspace invitation: ``/accept_invite TOKEN``."""
    token = (command.args or "").strip().split()[0] if command.args else ""
    if not token:
        await message.answer(
            "🎟 Использование:\n<code>/accept_invite ТОКЕН</code>\n\n"
            "Токен выдаётся владельцем пространства в дашборде "
            "(раздел «Команда»). Если приглашение пришло вам по email — "
            "владелец также может прислать токен в чат.",
            parse_mode="HTML",
        )
        return

    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, message.from_user)
        # Re-load with a fresh email value if any field changed.
        user = (
            await session.execute(select(User).where(User.id == user.id))
        ).scalar_one()
        membership = await accept_invitation(
            session, token=token, accepting_user=user
        )

    if not membership:
        await message.answer(
            "❌ Не удалось принять приглашение.\n\n"
            "Возможные причины:\n"
            "• токен уже использован, отозван или истёк;\n"
            "• приглашение адресовано другому Telegram ID или email;\n"
            "• токен набран с опечаткой.\n\n"
            "Попросите владельца выдать новое приглашение."
        )
        return

    role_label = _ROLE_LABELS.get(membership.role, membership.role)
    await message.answer(
        f"✅ Готово! Вы добавлены в пространство <b>#{membership.workspace_id}</b> "
        f"в роли <b>{role_label}</b>.\n\n"
        "Откройте /web и переключитесь на это пространство в разделе «Команда».",
        parse_mode="HTML",
    )
