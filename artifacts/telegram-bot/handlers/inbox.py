"""Telegram handlers for AI suggestions inbox."""
from aiogram import Router, F
from aiogram.filters import Command
from aiogram.types import Message, CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup

from sqlalchemy import select, func

from database import AsyncSessionLocal
from database.models import (
    SUGG_NEEDS_CONFIRM, SUGG_CREATED, SUGG_SUGGESTED,
    RULE_IMPORTANT, RULE_IGNORED, RULE_ALWAYS_TASK, RULE_NEVER_TASK, RULE_AI_HANDLE,
    ExternalMessage, SenderRule,
    TRIAGE_IMPORTANT_TASK, TRIAGE_AI_HANDLE, TRIAGE_IGNORE,
)
from services.user_service import get_or_create_user
from services.suggestion_service import (
    list_suggestions, confirm_suggestion, reject_suggestion, get_suggestion,
)
from services.sender_rules_service import upsert_rule, list_rules
from utils.html import h

router = Router()


def _kb(sid: int, sender_email: str = None) -> InlineKeyboardMarkup:
    rows = [
        [
            InlineKeyboardButton(text="✅ Подтвердить", callback_data=f"sg:confirm:{sid}"),
            InlineKeyboardButton(text="❌ Отклонить", callback_data=f"sg:reject:{sid}"),
        ]
    ]
    if sender_email:
        rows.append([
            InlineKeyboardButton(text="⭐ Важный отправитель", callback_data=f"sg:imp:{sid}"),
            InlineKeyboardButton(text="🚫 Игнор", callback_data=f"sg:ign:{sid}"),
        ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _format(s) -> str:
    src = {"gmail": "📧 Gmail", "yandex": "📨 Yandex", "google_calendar": "📅 Calendar"}.get(s.source_badge or "", s.source_badge or "—")
    parts = [
        f"{h(src)} • <b>{h(s.title)}</b>",
        f"От: <code>{h(s.sender_email or '—')}</code>",
    ]
    if s.summary:
        parts.append(f"📝 {h(s.summary[:300])}")
    if s.ai_reason:
        parts.append(f"💡 <i>{h(s.ai_reason[:200])}</i>")
    return "\n".join(parts)


@router.message(Command("inbox"))
async def cmd_inbox(message: Message):
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, message.from_user)
        items = await list_suggestions(session, user, limit=20)
    if not items:
        await message.answer("📭 Входящих от AI пока нет.\nПодключите Gmail/Yandex/Calendar в web-дашборде (/web).")
        return
    counts = {"needs_confirmation": 0, "suggested_by_ai": 0, "created": 0, "rejected": 0}
    for s in items:
        counts[s.status] = counts.get(s.status, 0) + 1
    await message.answer(
        f"📥 <b>Входящие</b>\n\n"
        f"⏳ Ждут подтверждения: <b>{counts.get('needs_confirmation',0)}</b>\n"
        f"💭 На рассмотрении: <b>{counts.get('suggested_by_ai',0)}</b>\n"
        f"✅ Создано задач: <b>{counts.get('created',0)}</b>\n"
        f"❌ Отклонено: <b>{counts.get('rejected',0)}</b>\n\n"
        f"Используйте /review для подтверждения.",
        parse_mode="HTML",
    )


@router.message(Command("review"))
async def cmd_review(message: Message):
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, message.from_user)
        items = await list_suggestions(session, user, status=SUGG_NEEDS_CONFIRM, limit=10)
    if not items:
        await message.answer("✨ Нечего подтверждать. Все входящие обработаны.")
        return
    await message.answer(f"📋 На подтверждение: <b>{len(items)}</b>", parse_mode="HTML")
    for s in items:
        await message.answer(_format(s), reply_markup=_kb(s.id, s.sender_email), parse_mode="HTML")


@router.message(Command("email_triage"))
async def cmd_email_triage(message: Message):
    """Show triage stats: how many emails went to each category."""
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, message.from_user)
        rows = await session.execute(
            select(ExternalMessage.triage_category, func.count(ExternalMessage.id))
            .where(ExternalMessage.user_id == user.id, ExternalMessage.kind == "email")
            .group_by(ExternalMessage.triage_category)
        )
        counts = {cat: cnt for cat, cnt in rows.all()}
    total = sum(counts.values())
    important = counts.get(TRIAGE_IMPORTANT_TASK, 0)
    handled = counts.get(TRIAGE_AI_HANDLE, 0)
    ignored = counts.get(TRIAGE_IGNORE, 0)
    untyped = counts.get(None, 0)
    await message.answer(
        "📊 <b>Сортировка почты</b>\n\n"
        f"Всего писем: <b>{total}</b>\n"
        f"📧 Важные (создана задача): <b>{important}</b>\n"
        f"🤖 ИИ обработал тихо: <b>{handled}</b>\n"
        f"🗑 Реклама / уведомления: <b>{ignored}</b>\n"
        f"⏳ Ещё не обработано: <b>{untyped}</b>\n\n"
        "Команды: /email_review — что требует решения, /email_rules — правила отправителей.",
        parse_mode="HTML",
    )


@router.message(Command("email_review"))
async def cmd_email_review(message: Message):
    """Same as /review but only emails awaiting confirmation."""
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, message.from_user)
        items = await list_suggestions(session, user, status=SUGG_NEEDS_CONFIRM, limit=10)
    items = [s for s in items if s.source_badge in ("gmail", "yandex")]
    if not items:
        await message.answer("✨ Писем, требующих решения, нет.")
        return
    await message.answer(f"📋 На проверку: <b>{len(items)}</b>", parse_mode="HTML")
    for s in items:
        await message.answer(_format(s), reply_markup=_kb(s.id, s.sender_email), parse_mode="HTML")


@router.message(Command("email_rules"))
async def cmd_email_rules(message: Message):
    """List sender rules grouped by type."""
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, message.from_user)
        rules = await list_rules(session, user)
    if not rules:
        await message.answer(
            "📜 Правил пока нет.\n\n"
            "Используйте кнопки в /review чтобы пометить отправителя "
            "важным или игнорируемым."
        )
        return
    label = {
        RULE_IMPORTANT: "⭐ Важные",
        RULE_IGNORED: "🚫 Игнор",
        RULE_ALWAYS_TASK: "✅ Всегда задача",
        RULE_NEVER_TASK: "🚷 Никогда задача",
        RULE_AI_HANDLE: "🤖 Только ИИ",
    }
    by_type: dict = {}
    for r in rules:
        by_type.setdefault(r.rule_type, []).append(r.sender_email)
    out = ["📜 <b>Правила отправителей</b>\n"]
    for rt, emails in by_type.items():
        out.append(f"\n<b>{label.get(rt, rt)}</b>")
        for e in emails[:30]:
            out.append(f"• <code>{h(e)}</code>")
    await message.answer("\n".join(out), parse_mode="HTML")


@router.callback_query(F.data.startswith("sg:"))
async def cb_suggestion(callback: CallbackQuery):
    _, action, sid = callback.data.split(":")
    sid = int(sid)
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, callback.from_user)
        s = await get_suggestion(session, sid, user)
        if not s:
            await callback.answer("Не найдено", show_alert=True)
            return
        sender = s.sender_email
        if action == "confirm":
            task = await confirm_suggestion(session, sid, user)
            await callback.answer("✅ Задача создана")
            await callback.message.edit_text(
                callback.message.html_text + f"\n\n✅ <b>Создана задача #{task.id if task else '—'}</b>",
                parse_mode="HTML",
            )
        elif action == "reject":
            await reject_suggestion(session, sid, user)
            await callback.answer("❌ Отклонено")
            await callback.message.edit_text(callback.message.html_text + "\n\n❌ <b>Отклонено</b>", parse_mode="HTML")
        elif action == "imp" and sender:
            await upsert_rule(session, user, sender, RULE_IMPORTANT)
            await callback.answer(f"⭐ {sender} → важный")
        elif action == "ign" and sender:
            await upsert_rule(session, user, sender, RULE_IGNORED)
            # auto-reject this suggestion too
            await reject_suggestion(session, sid, user)
            await callback.answer(f"🚫 {sender} → игнор")
            await callback.message.edit_text(
                callback.message.html_text + f"\n\n🚫 <b>{h(sender)} в игноре</b>",
                parse_mode="HTML",
            )
