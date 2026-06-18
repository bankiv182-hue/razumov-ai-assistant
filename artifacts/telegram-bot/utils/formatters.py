from datetime import datetime
from typing import List
from database.models import Task, Habit
from utils.html import h

PRIORITY_EMOJI = {
    "low": "🟢",
    "medium": "🟡",
    "high": "🟠",
    "urgent": "🔴",
}

PRIORITY_LABEL = {
    "low": "Низкий",
    "medium": "Средний",
    "high": "Высокий",
    "urgent": "Срочный",
}


def format_task(task: Task, index: int = None) -> str:
    prefix = f"{index}. " if index is not None else ""
    status = "✅" if task.is_done else "⬜"
    priority_emoji = PRIORITY_EMOJI.get(task.priority, "🟡")
    deadline_str = ""
    if task.deadline:
        now = datetime.utcnow()
        if task.deadline < now and not task.is_done:
            deadline_str = f" ⚠️ Просрочено: {task.deadline.strftime('%d.%m %H:%M')}"
        else:
            deadline_str = f" 📅 {task.deadline.strftime('%d.%m %H:%M')}"
    category_str = f" [{h(task.category)}]" if task.category else ""
    return f"{prefix}{status} {priority_emoji} <b>{h(task.title)}</b>{category_str}{deadline_str}"


def format_task_list(tasks: List[Task]) -> str:
    if not tasks:
        return "📭 Список задач пуст."
    lines = []
    for i, task in enumerate(tasks, 1):
        lines.append(format_task(task, i))
        if task.description:
            lines.append(f"   └ <i>{h(task.description)}</i>")
    return "\n".join(lines)


def format_habit(habit: Habit, index: int = None) -> str:
    prefix = f"{index}. " if index is not None else ""
    streak_str = f"🔥 Стрик: {habit.current_streak}" if habit.current_streak > 0 else "❄️ Стрик: 0"
    return f"{prefix}📌 <b>{h(habit.name)}</b> | {streak_str} | Рекорд: {habit.best_streak}"


def format_habit_list(habits: List[Habit]) -> str:
    if not habits:
        return "📭 Привычек пока нет."
    return "\n".join(format_habit(h, i) for i, h in enumerate(habits, 1))


def format_stats(stats: dict) -> str:
    total = stats["total"]
    done = stats["done"]
    pending = stats["pending"]
    overdue = stats["overdue"]
    rate = stats["completion_rate"]
    week_done = stats["week_done"]
    habits_count = stats["habits_count"]

    # Progress bar
    bar_len = 10
    filled = int(bar_len * rate / 100) if total > 0 else 0
    bar = "█" * filled + "░" * (bar_len - filled)

    lines = [
        "📊 <b>Аналитика продуктивности</b>",
        "",
        f"📋 Всего задач: <b>{total}</b>",
        f"✅ Выполнено: <b>{done}</b>",
        f"⏳ В работе: <b>{pending}</b>",
        f"⚠️ Просрочено: <b>{overdue}</b>",
        f"📈 Завершение: <b>{rate}%</b> [{bar}]",
        f"🗓 За неделю выполнено: <b>{week_done}</b>",
        f"🔄 Привычек: <b>{habits_count}</b>",
    ]

    if stats["by_category"]:
        lines.append("")
        lines.append("📂 <b>По категориям:</b>")
        for cat, count in stats["by_category"].items():
            lines.append(f"  • {h(cat)}: {count}")

    if stats["by_priority"]:
        lines.append("")
        lines.append("🎯 <b>По приоритету (активные):</b>")
        for prio, count in stats["by_priority"].items():
            emoji = PRIORITY_EMOJI.get(prio, "🟡")
            label = PRIORITY_LABEL.get(prio, prio)
            lines.append(f"  {emoji} {label}: {count}")

    return "\n".join(lines)
