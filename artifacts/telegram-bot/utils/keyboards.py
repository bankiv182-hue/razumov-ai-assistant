from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.utils.keyboard import InlineKeyboardBuilder
from typing import List
from database.models import Task, Habit


def main_menu_keyboard() -> InlineKeyboardMarkup:
    """Single inline keyboard with all bot commands grouped by purpose.

    Section labels are non-clickable buttons with callback_data="noop".
    """
    b = InlineKeyboardBuilder()

    # ── 📋 ЗАДАЧИ ──
    b.row(InlineKeyboardButton(text="─── 📋 ЗАДАЧИ ───", callback_data="noop"))
    b.row(
        InlineKeyboardButton(text="📋 Список задач", callback_data="menu_tasks"),
        InlineKeyboardButton(text="➕ Добавить", callback_data="add_task"),
    )
    b.row(
        InlineKeyboardButton(text="📅 План дня", callback_data="menu_plan"),
        InlineKeyboardButton(text="🧠 AI Директор", callback_data="menu_director"),
    )

    # ── 🔄 ПРИВЫЧКИ ──
    b.row(InlineKeyboardButton(text="─── 🔄 ПРИВЫЧКИ ───", callback_data="noop"))
    b.row(
        InlineKeyboardButton(text="🔄 Мои привычки", callback_data="menu_habits"),
        InlineKeyboardButton(text="➕ Новая", callback_data="add_habit"),
    )

    # ── 📝 ЗАМЕТКИ ──
    b.row(InlineKeyboardButton(text="─── 📝 ЗАМЕТКИ ───", callback_data="noop"))
    b.row(
        InlineKeyboardButton(text="📚 Мои заметки", callback_data="menu_notes"),
        InlineKeyboardButton(text="➕ Новая", callback_data="menu_note_add"),
    )
    b.row(
        InlineKeyboardButton(text="🔍 Поиск по заметкам", callback_data="menu_find_note"),
    )

    # ── 📥 ВХОДЯЩИЕ ──
    b.row(InlineKeyboardButton(text="─── 📥 AI-ВХОДЯЩИЕ ───", callback_data="noop"))
    b.row(
        InlineKeyboardButton(text="📥 Сводка", callback_data="menu_inbox"),
        InlineKeyboardButton(text="📋 На подтверждение", callback_data="menu_review"),
    )

    # ── ⭐ ОТПРАВИТЕЛИ ──
    b.row(InlineKeyboardButton(text="─── ⭐ ОТПРАВИТЕЛИ ───", callback_data="noop"))
    b.row(
        InlineKeyboardButton(text="⭐ Важные", callback_data="menu_imp_senders"),
        InlineKeyboardButton(text="🚫 Игнор", callback_data="menu_ign_senders"),
    )
    b.row(
        InlineKeyboardButton(text="📋 Все правила", callback_data="menu_all_rules"),
    )

    # ── 📊 ОБЗОР ──
    b.row(InlineKeyboardButton(text="─── 📊 ОБЗОР ───", callback_data="noop"))
    b.row(
        InlineKeyboardButton(text="📊 Аналитика", callback_data="menu_stats"),
        InlineKeyboardButton(text="📆 Стратегия недели", callback_data="menu_week"),
    )

    # ── 👥 КОМАНДА ──
    b.row(InlineKeyboardButton(text="─── 👥 КОМАНДА ───", callback_data="noop"))
    b.row(
        InlineKeyboardButton(text="👥 Рабочее пространство", callback_data="menu_workspace"),
    )
    b.row(
        InlineKeyboardButton(text="🎟 Принять приглашение", callback_data="menu_accept_invite"),
    )

    # ── 🌐 СЕРВИС ──
    b.row(InlineKeyboardButton(text="─── 🌐 СЕРВИС ───", callback_data="noop"))
    b.row(
        InlineKeyboardButton(text="🌐 Web-дашборд", callback_data="menu_web"),
        InlineKeyboardButton(text="ℹ️ Инструкция", callback_data="menu_help"),
    )

    return b.as_markup()


def tasks_keyboard(tasks: List[Task]) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for i, task in enumerate(tasks, 1):
        from utils.formatters import PRIORITY_EMOJI
        emoji = PRIORITY_EMOJI.get(task.priority, "🟡")
        label = f"{i}. {emoji} {task.title[:30]}"
        builder.row(
            InlineKeyboardButton(text=label, callback_data=f"task_view_{task.id}"),
        )
    builder.row(
        InlineKeyboardButton(text="➕ Добавить задачу", callback_data="add_task"),
        InlineKeyboardButton(text="🏠 Меню", callback_data="main_menu"),
    )
    return builder.as_markup()


def task_actions_keyboard(task_id: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text="✅ Выполнено", callback_data=f"task_done_{task_id}"),
        InlineKeyboardButton(text="🗑 Удалить", callback_data=f"task_delete_{task_id}"),
    )
    builder.row(
        InlineKeyboardButton(text="◀️ Назад к списку", callback_data="menu_tasks"),
    )
    return builder.as_markup()


def habits_keyboard(habits: List[Habit]) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for i, habit in enumerate(habits, 1):
        streak = f"🔥{habit.current_streak}" if habit.current_streak > 0 else "❄️0"
        label = f"{i}. {habit.name[:25]} {streak}"
        builder.row(
            InlineKeyboardButton(text=label, callback_data=f"habit_done_{habit.id}"),
        )
    builder.row(
        InlineKeyboardButton(text="➕ Добавить привычку", callback_data="add_habit"),
        InlineKeyboardButton(text="🏠 Меню", callback_data="main_menu"),
    )
    return builder.as_markup()


def back_to_menu_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text="🏠 Главное меню", callback_data="main_menu"),
    )
    return builder.as_markup()


def confirm_delete_keyboard(task_id: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text="✅ Да, удалить", callback_data=f"task_delete_confirm_{task_id}"),
        InlineKeyboardButton(text="❌ Отмена", callback_data=f"task_view_{task_id}"),
    )
    return builder.as_markup()
