"""Telegram handlers for sender rules (important / ignored)."""
from aiogram import Router
from aiogram.filters import Command, CommandObject
from aiogram.types import Message

from database import AsyncSessionLocal
from database.models import RULE_IMPORTANT, RULE_IGNORED
from services.user_service import get_or_create_user
from services.sender_rules_service import upsert_rule, remove_rule, list_rules

router = Router()


def _format_rules(rules) -> str:
    if not rules:
        return "—"
    return "\n".join(
        f"{'⭐' if r.rule_type == RULE_IMPORTANT else '🚫'} <code>{r.sender_email}</code>"
        for r in rules
    )


@router.message(Command("important_senders"))
async def cmd_important(message: Message):
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, message.from_user)
        rules = await list_rules(session, user, rule_type=RULE_IMPORTANT)
    await message.answer(f"⭐ <b>Важные отправители</b>\n\n{_format_rules(rules)}", parse_mode="HTML")


@router.message(Command("ignored_senders"))
async def cmd_ignored(message: Message):
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, message.from_user)
        rules = await list_rules(session, user, rule_type=RULE_IGNORED)
    await message.answer(f"🚫 <b>Игнорируемые отправители</b>\n\n{_format_rules(rules)}", parse_mode="HTML")


@router.message(Command("sender_rules"))
async def cmd_all_rules(message: Message):
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, message.from_user)
        rules = await list_rules(session, user)
    await message.answer(
        f"📋 <b>Все правила отправителей</b> ({len(rules)})\n\n{_format_rules(rules)}",
        parse_mode="HTML",
    )


@router.message(Command("mark_important"))
async def cmd_mark_imp(message: Message, command: CommandObject):
    email = (command.args or "").strip()
    if not email or "@" not in email:
        await message.answer("Использование: <code>/mark_important user@example.com</code>", parse_mode="HTML")
        return
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, message.from_user)
        await upsert_rule(session, user, email, RULE_IMPORTANT)
    await message.answer(f"⭐ <code>{email}</code> отмечен как важный.", parse_mode="HTML")


@router.message(Command("mark_ignore"))
async def cmd_mark_ign(message: Message, command: CommandObject):
    email = (command.args or "").strip()
    if not email or "@" not in email:
        await message.answer("Использование: <code>/mark_ignore user@example.com</code>", parse_mode="HTML")
        return
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, message.from_user)
        await upsert_rule(session, user, email, RULE_IGNORED)
    await message.answer(f"🚫 <code>{email}</code> в игноре.", parse_mode="HTML")


@router.message(Command("unmark_sender"))
async def cmd_unmark(message: Message, command: CommandObject):
    email = (command.args or "").strip()
    if not email:
        await message.answer("Использование: <code>/unmark_sender user@example.com</code>", parse_mode="HTML")
        return
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, message.from_user)
        ok = await remove_rule(session, user, email)
    await message.answer("🗑 Правило удалено." if ok else "Правило не найдено.")
