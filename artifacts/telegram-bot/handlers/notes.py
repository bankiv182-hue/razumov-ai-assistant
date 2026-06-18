"""Telegram handlers for the Notes feature."""
from aiogram import Router, F
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import Message

from database import AsyncSessionLocal
from services.user_service import get_or_create_user
from services.note_service import create_note, list_notes, search_notes, get_note, delete_note
from handlers.proofread_helper import proofread_or_finish, register_finisher
from utils.html import h, h_block

router = Router()


class NoteStates(StatesGroup):
    awaiting_text = State()
    awaiting_query = State()


def _format_note(note, *, full: bool = False) -> str:
    parts = [f"📝 <b>Заметка #{note.id}</b>  · {note.created_at.strftime('%d.%m.%Y %H:%M')}"]
    if note.summary:
        parts.append(f"<b>Суть:</b> {h(note.summary)}")
    import json as _json
    structured = {}
    if note.structured_json:
        try:
            structured = _json.loads(note.structured_json)
        except Exception:
            structured = {}
    if structured.get("key_points"):
        parts.append("<b>Ключевое:</b>\n" + "\n".join(f"• {h(p)}" for p in structured["key_points"][:6]))
    if structured.get("action_items"):
        parts.append("<b>Действия:</b>\n" + "\n".join(f"☐ {h(a)}" for a in structured["action_items"][:6]))
    if note.tags_csv:
        tags = " ".join(f"#{h(t.strip())}" for t in note.tags_csv.split(",") if t.strip())
        if tags:
            parts.append(tags)
    if full and note.raw_text:
        parts.append(f"\n<b>Оригинал:</b>\n<i>{h_block(note.raw_text[:1500])}</i>")
    return "\n\n".join(parts)


@router.message(Command("note"))
async def cmd_note(message: Message, command: CommandObject, state: FSMContext):
    """/note <text> — add new note. With no args: prompt for next message."""
    text = (command.args or "").strip()
    if not text:
        await state.set_state(NoteStates.awaiting_text)
        await message.answer("✏️ Пришлите текст заметки следующим сообщением.")
        return
    await proofread_or_finish(message, state, text=text, purpose="note")


@router.message(NoteStates.awaiting_text)
async def receive_note_text(message: Message, state: FSMContext):
    await state.clear()
    await proofread_or_finish(message, state, text=message.text or "", purpose="note")


async def _save_and_show(message_or_cb, text: str, _extra=None, _state=None):
    message = getattr(message_or_cb, "message", message_or_cb)
    from_user = getattr(message_or_cb, "from_user", message.from_user)
    text = (text or "").strip()
    if not text:
        await message.answer("Пустой текст — заметка не сохранена.")
        return
    await message.answer("⏳ Обрабатываю заметку...")
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, from_user)
        try:
            note = await create_note(session, user, text)
        except Exception as e:
            await message.answer(f"⚠️ Не удалось сохранить: {e}")
            return
    await message.answer(_format_note(note), parse_mode="HTML")


register_finisher("note", _save_and_show)


@router.message(Command("notes"))
async def cmd_notes(message: Message):
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, message.from_user)
        items = await list_notes(session, user, limit=10)
    if not items:
        await message.answer("📭 Заметок пока нет. Создайте первую через /note <текст>.")
        return
    await message.answer(f"📚 Последние заметки ({len(items)}):", parse_mode="HTML")
    for n in items:
        await message.answer(_format_note(n), parse_mode="HTML")


@router.message(Command("find_note"))
async def cmd_find_note(message: Message, command: CommandObject, state: FSMContext):
    """/find_note <query> — semantic search."""
    q = (command.args or "").strip()
    if not q:
        await state.set_state(NoteStates.awaiting_query)
        await message.answer("🔍 Что искать в заметках? Пришлите поисковый запрос следующим сообщением.")
        return
    await _do_search(message, q)


@router.message(NoteStates.awaiting_query)
async def receive_search_query(message: Message, state: FSMContext):
    await state.clear()
    await _do_search(message, message.text or "")


async def _do_search(message: Message, query: str):
    query = (query or "").strip()
    if not query:
        return
    await message.answer(f"🔍 Ищу «{h(query)}»...", parse_mode="HTML")
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, message.from_user)
        results = await search_notes(session, user, query, limit=5)
    if not results:
        await message.answer("Ничего не нашлось.")
        return
    await message.answer(f"Найдено: <b>{len(results)}</b>", parse_mode="HTML")
    for r in results:
        n = r["note"]
        await message.answer(_format_note(n), parse_mode="HTML")
