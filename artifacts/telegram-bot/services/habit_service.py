from datetime import datetime, timedelta
from typing import List, Optional
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from database.models import Habit, HabitCompletion, User


async def create_habit(
    session: AsyncSession,
    user: User,
    name: str,
    description: str = None,
    frequency: str = "daily",
) -> Habit:
    habit = Habit(
        user_id=user.id,
        name=name,
        description=description,
        frequency=frequency,
    )
    session.add(habit)
    await session.commit()
    await session.refresh(habit)
    return habit


async def get_habits(session: AsyncSession, user: User) -> List[Habit]:
    result = await session.execute(
        select(Habit).where(Habit.user_id == user.id).order_by(Habit.created_at)
    )
    return result.scalars().all()


async def get_habit_by_id(session: AsyncSession, habit_id: int, user: User) -> Optional[Habit]:
    result = await session.execute(
        select(Habit).where(Habit.id == habit_id, Habit.user_id == user.id)
    )
    return result.scalar_one_or_none()


async def complete_habit(session: AsyncSession, habit_id: int, user: User) -> Optional[Habit]:
    habit = await get_habit_by_id(session, habit_id, user)
    if not habit:
        return None

    today_start = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    existing = await session.execute(
        select(HabitCompletion).where(
            HabitCompletion.habit_id == habit_id,
            HabitCompletion.completed_at >= today_start,
        )
    )
    if existing.scalar_one_or_none():
        return habit  # already done today

    completion = HabitCompletion(habit_id=habit_id)
    session.add(completion)

    # Update streak
    yesterday_start = today_start - timedelta(days=1)
    yesterday_completion = await session.execute(
        select(HabitCompletion).where(
            HabitCompletion.habit_id == habit_id,
            HabitCompletion.completed_at >= yesterday_start,
            HabitCompletion.completed_at < today_start,
        )
    )
    if yesterday_completion.scalar_one_or_none():
        habit.current_streak += 1
    else:
        habit.current_streak = 1

    if habit.current_streak > habit.best_streak:
        habit.best_streak = habit.current_streak

    await session.commit()
    await session.refresh(habit)
    return habit


async def get_habit_completions_last_30_days(session: AsyncSession, habit: Habit) -> int:
    cutoff = datetime.utcnow() - timedelta(days=30)
    result = await session.execute(
        select(func.count(HabitCompletion.id)).where(
            HabitCompletion.habit_id == habit.id,
            HabitCompletion.completed_at >= cutoff,
        )
    )
    return result.scalar_one() or 0
