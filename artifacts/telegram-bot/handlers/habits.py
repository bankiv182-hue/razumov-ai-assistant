from aiogram import Router
from aiogram.filters import Command
from aiogram.types import Message, CallbackQuery
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from database import AsyncSessionLocal
from services import (
    get_or_create_user, create_habit, get_habits, get_habit_by_id,
    complete_habit, get_habit_completions_last_30_days
)
from utils import format_habit_list, habits_keyboard, back_to_menu_keyboard
from handlers.proofread_helper import proofread_or_finish, register_finisher

router = Router()


class AddHabitState(StatesGroup):
    waiting_for_name = State()
    waiting_for_description = State()


# ── View habits ───────────────────────────────────────────────────────────────

@router.message(Command("habit"))
async def cmd_habit(message: Message, state: FSMContext):
    await state.set_state(AddHabitState.waiting_for_name)
    await message.answer(
        "🔄 <b>Создание привычки</b>\n\nНапиши название привычки:",
        parse_mode="HTML",
    )


@router.callback_query(lambda c: c.data == "menu_habits")
async def cb_habits_menu(callback: CallbackQuery):
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, callback.from_user)
        habits = await get_habits(session, user)
    text = (
        "🔄 <b>Твои привычки</b>\n\n"
        + format_habit_list(habits)
        + "\n\n<i>Нажми на привычку, чтобы отметить выполнение сегодня.</i>"
    )
    await callback.message.edit_text(
        text, reply_markup=habits_keyboard(habits), parse_mode="HTML"
    )
    await callback.answer()


# ── Add habit FSM ─────────────────────────────────────────────────────────────

@router.callback_query(lambda c: c.data == "add_habit")
async def cb_add_habit(callback: CallbackQuery, state: FSMContext):
    await state.set_state(AddHabitState.waiting_for_name)
    await callback.message.edit_text(
        "🔄 <b>Создание привычки</b>\n\nНапиши название привычки:",
        parse_mode="HTML",
    )
    await callback.answer()


@router.message(AddHabitState.waiting_for_name)
async def process_habit_name(message: Message, state: FSMContext):
    # Proofread the name first; on Yes/No → continue with the description prompt.
    await proofread_or_finish(
        message, state, text=message.text or "", purpose="habit_name",
    )


async def _ask_habit_description(message_or_cb, name: str, _extra, state: FSMContext):
    """Finisher after the name is confirmed: stash chosen name, ask for description."""
    msg = getattr(message_or_cb, "message", message_or_cb)
    await state.update_data(name=name)
    await state.set_state(AddHabitState.waiting_for_description)
    await msg.answer(
        "📝 Добавь описание привычки или отправь <b>-</b> чтобы пропустить:",
        parse_mode="HTML",
    )


register_finisher("habit_name", _ask_habit_description)


@router.message(AddHabitState.waiting_for_description)
async def process_habit_description(message: Message, state: FSMContext):
    raw = (message.text or "").strip()
    data = await state.get_data()
    if raw == "-":
        # User opted out → no description, no proofreading needed.
        await state.clear()
        await _save_habit(message, "", {"name": data.get("name", ""), "skip_desc": True}, state)
        return
    # Keep the chosen name in extra so the finisher has it.
    await proofread_or_finish(
        message, state,
        text=raw,
        purpose="habit_desc",
        extra={"name": data.get("name", "")},
    )


async def _save_habit(message_or_cb, description_text: str, extra=None, state: FSMContext = None):
    msg = getattr(message_or_cb, "message", message_or_cb)
    from_user = getattr(message_or_cb, "from_user", msg.from_user)
    extra = extra or {}
    name = extra.get("name") or ""
    description = None if extra.get("skip_desc") else (description_text or None)

    # Always clear FSM state on completion so subsequent messages aren't
    # mis-routed back into the habit-description handler.
    if state is not None:
        try:
            await state.clear()
        except Exception:
            pass

    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, from_user)
        habit = await create_habit(session, user, name=name, description=description)

    text = (
        f"✅ <b>Привычка создана!</b>\n\n"
        f"📌 <b>{habit.name}</b>\n"
        f"🔥 Стрик: 0 дней\n"
        f"🏆 Рекорд: 0 дней\n\n"
        "<i>Отмечай выполнение каждый день, чтобы строить стрик!</i>"
    )
    await msg.answer(text, reply_markup=back_to_menu_keyboard(), parse_mode="HTML")


register_finisher("habit_desc", _save_habit)


# ── Complete habit ────────────────────────────────────────────────────────────

@router.message(Command("done_habit"))
async def cmd_done_habit(message: Message):
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, message.from_user)
        habits = await get_habits(session, user)
    if not habits:
        await message.answer("У тебя пока нет привычек. Используй /habit чтобы добавить.")
        return
    text = "🔄 <b>Выбери привычку для отметки:</b>\n\n" + format_habit_list(habits)
    await message.answer(text, reply_markup=habits_keyboard(habits), parse_mode="HTML")


@router.callback_query(lambda c: c.data.startswith("habit_done_"))
async def cb_habit_done(callback: CallbackQuery):
    habit_id = int(callback.data.split("_")[-1])
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, callback.from_user)
        habit = await complete_habit(session, habit_id, user)
        if habit:
            completions_30 = await get_habit_completions_last_30_days(session, habit)

    if not habit:
        await callback.answer("Привычка не найдена", show_alert=True)
        return

    streak_msg = ""
    if habit.current_streak >= 7:
        streak_msg = f"\n🏆 Невероятно! Стрик {habit.current_streak} дней подряд!"
    elif habit.current_streak >= 3:
        streak_msg = f"\n🔥 Отличный стрик: {habit.current_streak} дней!"
    else:
        streak_msg = f"\n✨ Продолжай! Стрик: {habit.current_streak} день"

    text = (
        f"✅ <b>{habit.name}</b> — выполнено!\n"
        f"🔥 Текущий стрик: <b>{habit.current_streak}</b>\n"
        f"🏆 Рекорд: <b>{habit.best_streak}</b>\n"
        f"📊 За 30 дней: <b>{completions_30}</b> выполнений"
        f"{streak_msg}"
    )

    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, callback.from_user)
        habits = await get_habits(session, user)

    await callback.message.edit_text(
        text, reply_markup=habits_keyboard(habits), parse_mode="HTML"
    )
    await callback.answer("✅ Отмечено!")
