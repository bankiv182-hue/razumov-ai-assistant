from aiogram import Router, F
from aiogram.filters import Command, StateFilter
from aiogram.types import Message, CallbackQuery
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup, default_state
from database import AsyncSessionLocal
from services import (
    get_or_create_user, create_task, get_tasks, get_task_by_id,
    mark_task_done, delete_task, parse_task_from_text, get_stats,
    schedule_task_reminder, cancel_task_reminder, DEFAULT_REMINDER_MINUTES
)
from utils import (
    format_task, format_task_list, tasks_keyboard,
    task_actions_keyboard, back_to_menu_keyboard, confirm_delete_keyboard,
    main_menu_keyboard
)
from utils.html import h
from handlers.proofread_helper import proofread_or_finish, register_finisher

router = Router()


class AddTaskState(StatesGroup):
    waiting_for_text = State()


# ── /list or menu_tasks ──────────────────────────────────────────────────────

@router.message(Command("list"))
async def cmd_list(message: Message):
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, message.from_user)
        tasks = await get_tasks(session, user)
    text = "📋 <b>Твои задачи:</b>\n\n" + format_task_list(tasks)
    await message.answer(text, reply_markup=tasks_keyboard(tasks), parse_mode="HTML")


@router.callback_query(lambda c: c.data == "menu_tasks")
async def cb_tasks(callback: CallbackQuery):
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, callback.from_user)
        tasks = await get_tasks(session, user)
    text = "📋 <b>Твои задачи:</b>\n\n" + format_task_list(tasks)
    await callback.message.edit_text(text, reply_markup=tasks_keyboard(tasks), parse_mode="HTML")
    await callback.answer()


# ── /add ─────────────────────────────────────────────────────────────────────

@router.message(Command("add"))
async def cmd_add(message: Message, state: FSMContext):
    await state.set_state(AddTaskState.waiting_for_text)
    await message.answer(
        "✍️ <b>Опиши задачу в свободной форме.</b>\n\n"
        "Например:\n"
        "<i>Позвонить Ивану по поводу контракта, срочно, до пятницы 18:00, работа</i>\n\n"
        "AI автоматически извлечёт заголовок, приоритет, дедлайн и категорию.",
        parse_mode="HTML",
    )


@router.callback_query(lambda c: c.data == "add_task")
async def cb_add_task(callback: CallbackQuery, state: FSMContext):
    await state.set_state(AddTaskState.waiting_for_text)
    await callback.message.edit_text(
        "✍️ <b>Опиши задачу в свободной форме.</b>\n\n"
        "Например:\n"
        "<i>Сдать отчёт до среды, высокий приоритет, категория: работа</i>\n\n"
        "AI автоматически структурирует задачу.",
        parse_mode="HTML",
    )
    await callback.answer()


async def _create_task_from_text(message_or_cb, raw_text: str, _extra=None, _state=None):
    """Finisher: parse text via AI and persist as a task.
    Accepts a Message or a CallbackQuery-shaped object exposing `.message` and `.from_user`.
    """
    message = getattr(message_or_cb, "message", message_or_cb)
    from_user = getattr(message_or_cb, "from_user", message.from_user)
    processing_msg = await message.answer("🤖 AI парсит задачу...")
    try:
        parsed = await parse_task_from_text(raw_text)
    except Exception as e:
        await processing_msg.edit_text(f"❌ Ошибка AI: {e}")
        return

    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, from_user)
        task = await create_task(
            session, user,
            title=parsed.get("title", raw_text[:100]),
            description=parsed.get("description"),
            category=parsed.get("category"),
            priority=parsed.get("priority", "medium"),
            deadline=parsed.get("deadline"),
            assignee=parsed.get("assignee"),
        )

    # Schedule push reminder 10 min before deadline (default)
    reminder_msg = ""
    if task.deadline:
        schedule_task_reminder(task, from_user.id, DEFAULT_REMINDER_MINUTES)
        reminder_msg = f"\n🔔 Напомню за {DEFAULT_REMINDER_MINUTES} минут до дедлайна"

    from utils.formatters import PRIORITY_EMOJI, PRIORITY_LABEL
    priority_emoji = PRIORITY_EMOJI.get(task.priority, "🟡")
    priority_label = PRIORITY_LABEL.get(task.priority, task.priority)
    deadline_str = task.deadline.strftime("%d.%m.%Y %H:%M") if task.deadline else "Не указан"

    text = (
        f"✅ <b>Задача создана!</b>\n\n"
        f"📌 <b>{h(task.title)}</b>\n"
        f"{priority_emoji} Приоритет: {h(priority_label)}\n"
        f"📂 Категория: {h(task.category or 'Общее')}\n"
        f"📅 Дедлайн: {h(deadline_str)}\n"
        f"👤 Ответственный: {h(task.assignee or 'Я')}"
        f"{reminder_msg}"
    )
    if task.description:
        text += f"\n📝 {h(task.description)}"

    await processing_msg.edit_text(text, reply_markup=back_to_menu_keyboard(), parse_mode="HTML")


@router.message(AddTaskState.waiting_for_text)
async def process_add_task(message: Message, state: FSMContext):
    await state.clear()
    await proofread_or_finish(
        message, state, text=message.text or "", purpose="task",
    )


# Register finisher so the proofread Yes/No callback can dispatch back here.
register_finisher("task", _create_task_from_text)


# ── Task view ─────────────────────────────────────────────────────────────────

@router.callback_query(lambda c: c.data.startswith("task_view_"))
async def cb_task_view(callback: CallbackQuery):
    task_id = int(callback.data.split("_")[-1])
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, callback.from_user)
        task = await get_task_by_id(session, task_id, user)
    if not task:
        await callback.answer("Задача не найдена", show_alert=True)
        return

    from utils.formatters import PRIORITY_EMOJI, PRIORITY_LABEL
    priority_emoji = PRIORITY_EMOJI.get(task.priority, "🟡")
    priority_label = PRIORITY_LABEL.get(task.priority, task.priority)
    deadline_str = task.deadline.strftime("%d.%m.%Y %H:%M") if task.deadline else "Не указан"
    status = "✅ Выполнена" if task.is_done else "⏳ В работе"

    text = (
        f"📌 <b>{h(task.title)}</b>\n\n"
        f"Статус: {status}\n"
        f"{priority_emoji} Приоритет: {h(priority_label)}\n"
        f"📂 Категория: {h(task.category or 'Общее')}\n"
        f"📅 Дедлайн: {h(deadline_str)}\n"
        f"👤 Ответственный: {h(task.assignee or 'Я')}"
    )
    if task.description:
        text += f"\n\n📝 <i>{h(task.description)}</i>"

    await callback.message.edit_text(
        text,
        reply_markup=task_actions_keyboard(task.id),
        parse_mode="HTML",
    )
    await callback.answer()


# ── Mark done ─────────────────────────────────────────────────────────────────

@router.callback_query(lambda c: c.data.startswith("task_done_"))
async def cb_task_done(callback: CallbackQuery):
    task_id = int(callback.data.split("_")[-1])
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, callback.from_user)
        task = await mark_task_done(session, task_id, user)
    if task:
        await callback.answer("✅ Задача выполнена! Молодец!", show_alert=True)
        # Refresh tasks list
        async with AsyncSessionLocal() as session:
            user = await get_or_create_user(session, callback.from_user)
            tasks = await get_tasks(session, user)
        text = "📋 <b>Твои задачи:</b>\n\n" + format_task_list(tasks)
        await callback.message.edit_text(text, reply_markup=tasks_keyboard(tasks), parse_mode="HTML")
    else:
        await callback.answer("Задача не найдена", show_alert=True)


# ── Delete ─────────────────────────────────────────────────────────────────────

@router.callback_query(lambda c: c.data.startswith("task_delete_") and "confirm" not in c.data)
async def cb_task_delete(callback: CallbackQuery):
    task_id = int(callback.data.split("_")[-1])
    await callback.message.edit_text(
        "🗑 <b>Удалить задачу?</b>\n\nЭто действие нельзя отменить.",
        reply_markup=confirm_delete_keyboard(task_id),
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(lambda c: c.data.startswith("task_delete_confirm_"))
async def cb_task_delete_confirm(callback: CallbackQuery):
    task_id = int(callback.data.split("_")[-1])
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, callback.from_user)
        deleted = await delete_task(session, task_id, user)
    if deleted:
        cancel_task_reminder(task_id)
        await callback.answer("🗑 Задача удалена", show_alert=True)
        async with AsyncSessionLocal() as session:
            user = await get_or_create_user(session, callback.from_user)
            tasks = await get_tasks(session, user)
        text = "📋 <b>Твои задачи:</b>\n\n" + format_task_list(tasks)
        await callback.message.edit_text(text, reply_markup=tasks_keyboard(tasks), parse_mode="HTML")
    else:
        await callback.answer("Задача не найдена", show_alert=True)


