"""Telegram handlers for the WhatsApp Business integration.

All commands reuse existing services — they do not duplicate any business
logic from the dashboard or web API.
"""
from aiogram import Router
from aiogram.filters import Command, CommandObject
from aiogram.types import Message
from sqlalchemy import select

from database import AsyncSessionLocal
from database.models import (
    WhatsAppMessage, AISuggestion, RULE_IMPORTANT, RULE_IGNORED,
    SUGG_NEEDS_CONFIRM,
)
from services.user_service import get_or_create_user
from services.sender_rules_service import upsert_rule, remove_rule, list_rules
from services.whatsapp_connector import list_messages as wa_list_messages
from utils.html import h

router = Router()


def _fmt_msg(m: WhatsAppMessage) -> str:
    when = m.received_at.strftime("%d.%m %H:%M") if m.received_at else "—"
    direction = "→" if m.is_outbound else "←"
    txt = (m.text or "(без текста)")[:160]
    return f"<b>{when}</b> {direction} <code>{h(m.sender or '—')}</code>\n{h(txt)}"


@router.message(Command("whatsapp_inbox"))
async def cmd_inbox(message: Message):
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, message.from_user)
        msgs = await wa_list_messages(session, user, limit=10)
    if not msgs:
        await message.answer("📭 Нет WhatsApp-сообщений. Подключите номер в /dashboard → WhatsApp.")
        return
    body = "\n\n".join(_fmt_msg(m) for m in msgs)
    await message.answer(f"💬 <b>WhatsApp Inbox</b> (последние {len(msgs)})\n\n{body}", parse_mode="HTML")


@router.message(Command("whatsapp_review"))
async def cmd_review(message: Message):
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, message.from_user)
        res = await session.execute(
            select(AISuggestion).where(
                AISuggestion.user_id == user.id,
                AISuggestion.source_badge == "whatsapp",
                AISuggestion.status == SUGG_NEEDS_CONFIRM,
            ).order_by(AISuggestion.created_at.desc()).limit(10)
        )
        suggs = res.scalars().all()
    if not suggs:
        await message.answer("✅ Нет WhatsApp-предложений на подтверждение.")
        return
    lines = []
    for s in suggs:
        lines.append(
            f"#{s.id} <b>{h(s.title)}</b>\n"
            f"  от: <code>{h(s.sender_email or '—')}</code>\n"
            f"  AI: {h((s.ai_reason or '—')[:160])}\n"
            f"  → подтвердить: <code>/inbox</code>"
        )
    await message.answer("📋 <b>WhatsApp на подтверждение</b>\n\n" + "\n\n".join(lines), parse_mode="HTML")


@router.message(Command("mark_whatsapp_important"))
async def cmd_mark_important(message: Message, command: CommandObject):
    phone = (command.args or "").strip()
    if not phone:
        await message.answer("Использование: <code>/mark_whatsapp_important 79991234567</code>", parse_mode="HTML")
        return
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, message.from_user)
        await upsert_rule(session, user, phone, RULE_IMPORTANT)
    await message.answer(f"⭐ WhatsApp <code>{h(phone)}</code> отмечен как важный.", parse_mode="HTML")


@router.message(Command("mark_whatsapp_ignore"))
async def cmd_mark_ignore(message: Message, command: CommandObject):
    phone = (command.args or "").strip()
    if not phone:
        await message.answer("Использование: <code>/mark_whatsapp_ignore 79991234567</code>", parse_mode="HTML")
        return
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, message.from_user)
        await upsert_rule(session, user, phone, RULE_IGNORED)
    await message.answer(f"🚫 WhatsApp <code>{h(phone)}</code> в игноре.", parse_mode="HTML")


@router.message(Command("whatsapp_rules"))
async def cmd_rules(message: Message):
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, message.from_user)
        rules = await list_rules(session, user)
    # Show only WA-style rules (purely numeric senders or no @).
    wa_rules = [r for r in rules if r.sender_email and "@" not in r.sender_email]
    if not wa_rules:
        await message.answer("📋 Нет правил для WhatsApp-контактов.")
        return
    lines = [
        f"{'⭐' if r.rule_type == RULE_IMPORTANT else '🚫'} <code>{h(r.sender_email)}</code>"
        for r in wa_rules
    ]
    await message.answer("📋 <b>Правила WhatsApp-контактов</b>\n\n" + "\n".join(lines), parse_mode="HTML")
