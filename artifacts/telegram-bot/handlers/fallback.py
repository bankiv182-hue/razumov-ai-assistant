"""Default text handler.

Decision tree (no MTProto, no userbot, never reads whole groups):

- Master kill-switch off → silently ignore.
- Forwarded message → mirror into Telegram inbox (never auto-creates a
  task), regardless of chat type.
- Private chat + plain text → legacy behaviour: AI parses it into a Task.
- Group / supergroup → only react when the bot is @mentioned, replied to
  or addressed via a command, AND group capture is allowed.

Every dynamic value that we send back to Telegram passes through
``utils.html.h`` to defuse HTML injection from forwarded payloads.
"""
import logging

from aiogram import Bot, F, Router
from aiogram.filters import StateFilter
from aiogram.fsm.state import default_state
from aiogram.types import (
    CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message,
)
from sqlalchemy import select, update

from database import AsyncSessionLocal
from database.models import UnifiedInboxItem
from handlers.tasks import _create_task_from_text
from services.user_service import get_or_create_user
from services.task_service import create_task
from services.telegram_inbox_service import (
    capture_message, decide_capture, is_chat_full_capture,
    get_settings as get_settings_for,
)
from utils.html import h

logger = logging.getLogger(__name__)
router = Router()


def _is_forwarded(message: Message) -> bool:
    return bool(
        getattr(message, "forward_origin", None)
        or getattr(message, "forward_from", None)
        or getattr(message, "forward_from_chat", None)
        or getattr(message, "forward_sender_name", None)
    )


def _forwarded_filter(message: Message) -> bool:
    """Magic-filter-friendly: matches any forwarded message regardless of kind.

    Used to catch forwards that have no plain text (photo, voice, document,
    video, sticker, caption-only, etc.) — the text-only handler below would
    otherwise drop them silently and the user gets no acknowledgement.
    """
    return _is_forwarded(message)


def _is_bot_mentioned(message: Message, bot_username: str | None, bot_id: int | None) -> bool:
    if not bot_username and not bot_id:
        return False
    text = (message.text or message.caption or "") or ""
    entities = list(message.entities or []) + list(message.caption_entities or [])
    for ent in entities:
        if ent.type == "mention" and bot_username:
            mention = text[ent.offset : ent.offset + ent.length]
            if mention.lower() == f"@{bot_username.lower()}":
                return True
        if ent.type == "text_mention" and bot_id:
            user = getattr(ent, "user", None)
            if user and getattr(user, "id", None) == bot_id:
                return True
    return False


def _is_reply_to_bot(message: Message, bot_id: int | None) -> bool:
    rt = message.reply_to_message
    if rt is None or rt.from_user is None or bot_id is None:
        return False
    return bool(rt.from_user.is_bot and rt.from_user.id == bot_id)


def _is_command(message: Message) -> bool:
    text = message.text or message.caption or ""
    return text.startswith("/")


def _forward_kinds(message: Message) -> str:
    kind_bits = []
    if getattr(message, "photo", None):       kind_bits.append("фото")
    if getattr(message, "voice", None):       kind_bits.append("голосовое")
    if getattr(message, "video", None):       kind_bits.append("видео")
    if getattr(message, "video_note", None):  kind_bits.append("кружок")
    if getattr(message, "document", None):    kind_bits.append("документ")
    if getattr(message, "audio", None):       kind_bits.append("аудио")
    if getattr(message, "sticker", None):     kind_bits.append("стикер")
    return ", ".join(kind_bits)


@router.message(StateFilter(default_state), _forwarded_filter)
async def fallback_forwarded(message: Message, bot: Bot):
    """Any forwarded message (text, photo, voice, document, video, sticker,
    caption-only…) — mirror into Telegram inbox. Registered BEFORE the text
    handler so non-text forwards don't fall through to nothing.

    Wrapped in a broad try/except so a backend hiccup never leaves a private
    forward silently unanswered — the #1 way this looks "broken" to the user.
    Never auto-creates a task; instead offers an explicit inline button.
    """
    chat_type = message.chat.type if message.chat else "private"
    is_private = chat_type == "private"
    logger.info(
        "forwarded message received chat_type=%s kinds=[%s] has_text=%s",
        chat_type, _forward_kinds(message),
        bool(getattr(message, "text", None) or getattr(message, "caption", None)),
    )

    try:
        async with AsyncSessionLocal() as session:
            user = await get_or_create_user(session, message.from_user)
            s = await get_settings_for(session, user)
            if not (s.capture_enabled and s.capture_forwarded_messages):
                if is_private:
                    await message.answer(
                        "ℹ️ Сбор пересланных сообщений выключен. Включи "
                        "<code>/tg_capture_on</code> и проверь "
                        "<code>/tg_capture_status</code>.",
                        parse_mode="HTML",
                    )
                return

            item = await capture_message(
                session, user, message=message, is_forwarded=True,
            )
            item_id = getattr(item, "id", None) if item else None
    except Exception:
        logger.exception("failed to capture forwarded message")
        if is_private:
            await message.answer(
                "⚠️ Не получилось сохранить пересланное сообщение — попробуй ещё раз "
                "чуть позже. Если повторится, напиши /start.",
            )
        return

    if not is_private:
        return

    snippet_src = (
        getattr(message, "text", None)
        or getattr(message, "caption", None)
        or ""
    ).strip()
    snippet = h(snippet_src[:200]) if snippet_src else "<i>без текста</i>"
    kinds = _forward_kinds(message)
    kind = (" · " + kinds) if kinds else ""

    markup = None
    if item_id and snippet_src:
        markup = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(
                text="✅ Создать задачу",
                callback_data=f"fwd:task:{item_id}",
            ),
        ]])

    await message.answer(
        f"📥 <b>Переслано — сохранил в Telegram-входящие.</b>{h(kind)}\n"
        "Задача автоматически не создана. Нажми кнопку ниже, чтобы создать её, "
        "или смотри <code>/tg_inbox</code> и <code>/tg_review</code>.\n\n"
        f"<i>{snippet}</i>",
        parse_mode="HTML",
        reply_markup=markup,
    )


@router.callback_query(F.data.startswith("fwd:task:"))
async def fwd_create_task(cq: CallbackQuery):
    """Explicit user action: turn a forwarded inbox item into a real task."""
    try:
        item_id = int(cq.data.split(":")[2])
    except (ValueError, IndexError):
        await cq.answer("Некорректная команда.")
        return

    try:
        async with AsyncSessionLocal() as session:
            user = await get_or_create_user(session, cq.from_user)
            item = (await session.execute(
                select(UnifiedInboxItem).where(
                    UnifiedInboxItem.id == item_id,
                    UnifiedInboxItem.user_id == user.id,
                )
            )).scalar_one_or_none()
            if item is None:
                await cq.answer("Запись не найдена.")
                return
            if item.task_id:
                await cq.answer("Задача уже создана.")
                return

            title_src = (
                item.body_text or item.subject or item.body_snippet or ""
            ).strip()
            if not title_src:
                await cq.answer("Нет текста для задачи.")
                return

            title = title_src.splitlines()[0][:200]
            description = title_src[:2000] if title_src != title else None
            task = await create_task(
                session, user, title=title, description=description,
                category="Входящие",
            )
            # Atomically claim the row: link the task only while task_id is
            # still NULL. If a concurrent press won the race (rowcount == 0),
            # undo our task so exactly one is ever created.
            res = await session.execute(
                update(UnifiedInboxItem)
                .where(
                    UnifiedInboxItem.id == item_id,
                    UnifiedInboxItem.task_id.is_(None),
                )
                .values(task_id=task.id)
            )
            if res.rowcount == 0:
                await session.delete(task)
                await session.commit()
                await cq.answer("Задача уже создана.")
                return
            await session.commit()
    except Exception:
        logger.exception("failed to create task from forwarded item %s", item_id)
        await cq.answer("⚠️ Не удалось создать задачу. Попробуй позже.")
        return

    try:
        await cq.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    await cq.answer("✅ Задача создана")
    await cq.message.answer(
        f"✅ <b>Создал задачу:</b> {h(title)}",
        parse_mode="HTML",
    )


@router.message(StateFilter(default_state), F.text & ~F.text.startswith("/"))
async def fallback_text(message: Message, bot: Bot):
    """Plain text outside any FSM state — route via capture decision."""
    me = await bot.me()
    bot_username = getattr(me, "username", None)
    bot_id = getattr(me, "id", None)

    chat_type = message.chat.type if message.chat else "private"
    is_fwd = _is_forwarded(message)
    is_mention = _is_bot_mentioned(message, bot_username, bot_id)
    is_reply = _is_reply_to_bot(message, bot_id)
    is_cmd = _is_command(message)

    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, message.from_user)
        decision = await decide_capture(
            session, user,
            chat_type=chat_type,
            is_forwarded=is_fwd,
            is_bot_mentioned=is_mention,
            is_reply_to_bot=is_reply,
            is_command=is_cmd,
        )

        # Per-chat opt-in: capture all in groups the user explicitly enabled.
        if (
            not decision.capture
            and not decision.create_task
            and chat_type in ("group", "supergroup")
            and not is_fwd
            and (await get_settings_for(session, user)).capture_enabled
            and await is_chat_full_capture(session, user, message.chat.id)
        ):
            decision = type(decision)(True, False, "group_full_capture")

        if decision.capture:
            item = await capture_message(
                session, user, message=message, is_forwarded=is_fwd,
            )
            if chat_type == "private" and item is not None:
                # Acknowledge in private only — never spam groups.
                snippet = h((item.body_snippet or "")[:200])
                await message.answer(
                    "📥 <b>Сохранил в Telegram-входящие.</b>\n"
                    "Задача автоматически не создана — посмотри <code>/tg_inbox</code> "
                    "или <code>/tg_review</code>.\n\n"
                    f"<i>{snippet}</i>",
                    parse_mode="HTML",
                )
            return

    if decision.create_task:
        await _create_task_from_text(message, message.text)
