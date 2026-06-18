from datetime import datetime, timedelta
from typing import Dict, Any
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from database.models import Task, Habit, HabitCompletion, User


async def get_stats(session: AsyncSession, user: User) -> Dict[str, Any]:
    # Total tasks
    total_result = await session.execute(
        select(func.count(Task.id)).where(Task.user_id == user.id)
    )
    total = total_result.scalar_one() or 0

    # Done tasks
    done_result = await session.execute(
        select(func.count(Task.id)).where(Task.user_id == user.id, Task.is_done == True)
    )
    done = done_result.scalar_one() or 0

    # Overdue tasks
    now = datetime.utcnow()
    overdue_result = await session.execute(
        select(func.count(Task.id)).where(
            Task.user_id == user.id,
            Task.is_done == False,
            Task.deadline < now,
        )
    )
    overdue = overdue_result.scalar_one() or 0

    # Tasks by category
    cat_result = await session.execute(
        select(Task.category, func.count(Task.id))
        .where(Task.user_id == user.id, Task.is_done == False)
        .group_by(Task.category)
    )
    by_category = {row[0] or "Без категории": row[1] for row in cat_result.all()}

    # Tasks by priority
    prio_result = await session.execute(
        select(Task.priority, func.count(Task.id))
        .where(Task.user_id == user.id, Task.is_done == False)
        .group_by(Task.priority)
    )
    by_priority = {row[0]: row[1] for row in prio_result.all()}

    # Completion rate (last 7 days)
    week_ago = now - timedelta(days=7)
    week_done_result = await session.execute(
        select(func.count(Task.id)).where(
            Task.user_id == user.id,
            Task.is_done == True,
            Task.completed_at >= week_ago,
        )
    )
    week_done = week_done_result.scalar_one() or 0

    # Habits count
    habits_result = await session.execute(
        select(func.count(Habit.id)).where(Habit.user_id == user.id)
    )
    habits_count = habits_result.scalar_one() or 0

    completion_rate = round((done / total * 100) if total > 0 else 0, 1)

    return {
        "total": total,
        "done": done,
        "pending": total - done,
        "overdue": overdue,
        "completion_rate": completion_rate,
        "by_category": by_category,
        "by_priority": by_priority,
        "week_done": week_done,
        "habits_count": habits_count,
    }
