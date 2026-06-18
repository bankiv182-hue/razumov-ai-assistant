"""AI Suggestion lifecycle: suggested_by_ai → needs_confirmation → created/rejected."""
import json
from datetime import datetime
from typing import List, Optional, Dict, Any
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from database.models import (
    AISuggestion, ExternalMessage, User, Task,
    SUGG_SUGGESTED, SUGG_NEEDS_CONFIRM, SUGG_CREATED, SUGG_REJECTED,
)


async def create_suggestion(
    session: AsyncSession,
    user: User,
    *,
    title: str,
    summary: str,
    ai_reason: str,
    suggestion_type: str = "task",
    source_badge: str = None,
    sender_email: str = None,
    payload: Dict[str, Any] = None,
    confidence: float = 0.5,
    external_message_id: int = None,
    initial_status: str = SUGG_NEEDS_CONFIRM,
) -> AISuggestion:
    s = AISuggestion(
        user_id=user.id,
        external_message_id=external_message_id,
        status=initial_status,
        suggestion_type=suggestion_type,
        source_badge=source_badge,
        title=title[:500],
        summary=summary,
        ai_reason=ai_reason,
        confidence=confidence,
        payload_json=json.dumps(payload or {}, ensure_ascii=False, default=str),
        sender_email=(sender_email or "").lower() or None,
    )
    session.add(s)
    await session.commit()
    await session.refresh(s)
    return s


async def list_suggestions(
    session: AsyncSession,
    user: User,
    status: Optional[str] = None,
    limit: int = 100,
) -> List[AISuggestion]:
    q = select(AISuggestion).where(AISuggestion.user_id == user.id)
    if status:
        q = q.where(AISuggestion.status == status)
    q = q.order_by(AISuggestion.created_at.desc()).limit(limit)
    res = await session.execute(q)
    return res.scalars().all()


async def get_suggestion(session: AsyncSession, sid: int, user: User) -> Optional[AISuggestion]:
    res = await session.execute(
        select(AISuggestion).where(AISuggestion.id == sid, AISuggestion.user_id == user.id)
    )
    return res.scalar_one_or_none()


async def confirm_suggestion(session: AsyncSession, sid: int, user: User) -> Optional[Task]:
    """Confirm: create real Task from suggestion payload, mark suggestion as 'created'."""
    from services.task_service import create_task  # local import to avoid cycle
    s = await get_suggestion(session, sid, user)
    if not s or s.status in (SUGG_CREATED, SUGG_REJECTED):
        return None
    payload = json.loads(s.payload_json or "{}")
    deadline_raw = payload.get("deadline")
    deadline = None
    if deadline_raw:
        try:
            deadline = datetime.fromisoformat(str(deadline_raw).replace("Z", "+00:00"))
            if deadline.tzinfo is not None:
                deadline = deadline.replace(tzinfo=None)
        except Exception:
            deadline = None
    task = await create_task(
        session, user,
        title=payload.get("title") or s.title,
        description=payload.get("description") or s.summary,
        category=payload.get("category") or "Входящие",
        priority=payload.get("priority") or "medium",
        deadline=deadline,
        assignee=payload.get("assignee"),
    )
    s.status = SUGG_CREATED
    s.confirmed_at = datetime.utcnow()
    s.created_task_id = task.id
    await session.commit()
    return task


async def reject_suggestion(session: AsyncSession, sid: int, user: User) -> bool:
    s = await get_suggestion(session, sid, user)
    if not s or s.status in (SUGG_CREATED, SUGG_REJECTED):
        return False
    s.status = SUGG_REJECTED
    s.rejected_at = datetime.utcnow()
    await session.commit()
    return True


async def mark_notified(session: AsyncSession, sid: int):
    res = await session.execute(select(AISuggestion).where(AISuggestion.id == sid))
    s = res.scalar_one_or_none()
    if s:
        s.notified_at = datetime.utcnow()
        await session.commit()


async def count_pending(session: AsyncSession, user: User) -> int:
    res = await session.execute(
        select(AISuggestion).where(
            AISuggestion.user_id == user.id,
            AISuggestion.status == SUGG_NEEDS_CONFIRM,
        )
    )
    return len(res.scalars().all())
