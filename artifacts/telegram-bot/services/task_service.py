from datetime import datetime
from typing import List, Optional
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update
from database.models import Task, User


async def create_task(
    session: AsyncSession,
    user: User,
    title: str,
    description: str = None,
    category: str = None,
    priority: str = "medium",
    deadline: datetime = None,
    assignee: str = None,
) -> Task:
    task = Task(
        user_id=user.id,
        title=title,
        description=description,
        category=category,
        priority=priority,
        deadline=deadline,
        assignee=assignee,
    )
    session.add(task)
    await session.commit()
    await session.refresh(task)
    return task


async def get_tasks(
    session: AsyncSession,
    user: User,
    include_done: bool = False,
) -> List[Task]:
    query = select(Task).where(Task.user_id == user.id)
    if not include_done:
        query = query.where(Task.is_done == False)
    query = query.order_by(Task.created_at.desc())
    result = await session.execute(query)
    return result.scalars().all()


async def get_task_by_id(session: AsyncSession, task_id: int, user: User) -> Optional[Task]:
    result = await session.execute(
        select(Task).where(Task.id == task_id, Task.user_id == user.id)
    )
    return result.scalar_one_or_none()


async def mark_task_done(session: AsyncSession, task_id: int, user: User) -> Optional[Task]:
    task = await get_task_by_id(session, task_id, user)
    if task:
        task.is_done = True
        task.completed_at = datetime.utcnow()
        await session.commit()
        await session.refresh(task)
    return task


async def delete_task(session: AsyncSession, task_id: int, user: User) -> bool:
    task = await get_task_by_id(session, task_id, user)
    if task:
        await session.delete(task)
        await session.commit()
        return True
    return False


async def postpone_overdue_tasks(session: AsyncSession) -> int:
    now = datetime.utcnow()
    result = await session.execute(
        select(Task).where(Task.deadline < now, Task.is_done == False)
    )
    tasks = result.scalars().all()
    count = 0
    for task in tasks:
        task.postponed_count += 1
        count += 1
    if count:
        await session.commit()
    return count


async def get_overdue_tasks(session: AsyncSession, user: User) -> List[Task]:
    now = datetime.utcnow()
    result = await session.execute(
        select(Task).where(
            Task.user_id == user.id,
            Task.deadline < now,
            Task.is_done == False,
        )
    )
    return result.scalars().all()
