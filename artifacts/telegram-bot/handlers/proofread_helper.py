"""
Shared proofread-confirmation helper for the Telegram bot.

Flow used by /add (task), /note, /habit:
1. User sends free-text input.
2. We call `proofread_text`.
3. If nothing changed → caller proceeds with the original text.
4. If changed → we send a message showing the corrected version
   with [Да, сохранить] / [Нет, оригинал] buttons. The original AND
   corrected texts are stashed in the FSM context. On click we resume
   the saving flow via the callback registered by the caller.
"""
from __future__ import annotations

import logging
from typing import Awaitable, Callable

from aiogram import Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message,
)

from services.proofread_service import proofread_text

logger = logging.getLogger(__name__)
router = Router()


class ProofreadState(StatesGroup):
    waiting_choice = State()


# Caller registers a coroutine here keyed by purpose ("task" | "note" | "habit_name" | "habit_desc")
# Signature: async def handler(message_or_callback, text: str, extra: dict, state: FSMContext)
_FINISHERS: dict[str, Callable[..., Awaitable[None]]] = {}


def register_finisher(
    purpose: str,
    handler: Callable[..., Awaitable[None]],
) -> None:
    _FINISHERS[purpose] = handler


def _confirm_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✅ Да, сохранить", callback_data="pf:y"),
        InlineKeyboardButton(text="↩️ Нет, оригинал", callback_data="pf:n"),
    ]])


async def proofread_or_finish(
    message: Message,
    state: FSMContext,
    *,
    text: str,
    purpose: str,
    extra: dict | None = None,
) -> None:
    """Either ask for Yes/No confirmation or call the registered finisher
    immediately if no spelling changes were suggested.

    `extra` is opaque payload stored in FSM and forwarded to the finisher
    (e.g. {"name": "..."} for the second step of the habit flow).
    """
    raw = (text or "").strip()
    extra = extra or {}
    if not raw:
        finisher = _FINISHERS.get(purpose)
        if finisher:
            # Let the finisher handle the empty-text edge case itself.
            await finisher(_PseudoCallback(message), raw, extra, state)
        return

    try:
        result = await proofread_text(raw)
    except Exception as e:
        logger.warning("proofread_or_finish: proofread failed (%s); using original", e)
        result = {"original": raw, "corrected": raw, "changed": False}

    corrected = result["corrected"]

    if not result["changed"]:
        # No correction needed — proceed straight to the finisher.
        finisher = _FINISHERS.get(purpose)
        if finisher is None:
            logger.error("No proofread finisher registered for purpose=%s", purpose)
            return
        await finisher(_PseudoCallback(message), raw, extra, state)
        return

    # Changed: stash and ask.
    await state.set_state(ProofreadState.waiting_choice)
    await state.update_data(
        pf_original=raw,
        pf_corrected=corrected,
        pf_purpose=purpose,
        pf_extra=extra,
    )
    await message.answer(
        "✏️ <b>Я нашёл опечатки. Сохранить исправленный вариант?</b>\n\n"
        f"<b>Было:</b> <i>{_escape(raw)}</i>\n"
        f"<b>Станет:</b> <b>{_escape(corrected)}</b>",
        reply_markup=_confirm_kb(),
        parse_mode="HTML",
    )


def _escape(s: str) -> str:
    return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


@router.callback_query(ProofreadState.waiting_choice, lambda c: c.data in ("pf:y", "pf:n"))
async def cb_proofread_choice(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    original = data.get("pf_original", "")
    corrected = data.get("pf_corrected", original)
    purpose = data.get("pf_purpose", "")
    extra = data.get("pf_extra", {}) or {}
    chosen = corrected if callback.data == "pf:y" else original

    await state.clear()

    finisher = _FINISHERS.get(purpose)
    if finisher is None:
        await callback.answer("Не удалось продолжить", show_alert=True)
        return

    await callback.answer("✅ Сохраняю..." if callback.data == "pf:y" else "↩️ Использую оригинал")
    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    await finisher(callback, chosen, extra, state)


class _PseudoCallback:
    """Adapter so finishers can use the same `.message` interface whether
    they were invoked by an immediate text message or by a Yes/No callback."""

    def __init__(self, message: Message):
        self.message = message
        self.from_user = message.from_user

    async def answer(self, *args, **kwargs):  # noqa: D401 - mimic CallbackQuery.answer
        return None
