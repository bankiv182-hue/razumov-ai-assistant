"""Daily Brief assembler.

Pure data aggregation — no LLM call (kept simple to be reliable). The
LLM-flavoured `executive_summary` is built from the data we already have;
callers may upgrade it to a real LLM call later via services.llm.
"""
from __future__ import annotations

import logging
from datetime import datetime, date, timedelta
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field
from sqlalchemy import select, and_, or_
from sqlalchemy.ext.asyncio import AsyncSession

from database.models import (
    Task, AIAction, UnifiedInboxItem, Document, Project, Contact, User,
    INBOX_REQUIRES_ACTION, INBOX_AI_HANDLE, INBOX_STATUS_PROCESSED,
    INBOX_STATUS_ACTION_CREATED,
    AC_NEEDS_APPROVAL, AC_DRAFT, AC_EXECUTED,
    DOCSTATUS_NEEDS_ACTION, DOCSTATUS_NEW,
    PROJECT_ACTIVE,
)

logger = logging.getLogger(__name__)


class BriefItem(BaseModel):
    id: Optional[int] = None
    title: str
    subtitle: Optional[str] = None
    meta: Dict[str, Any] = Field(default_factory=dict)


class DailyBrief(BaseModel):
    date: date
    user_id: int
    urgent_tasks: List[BriefItem] = Field(default_factory=list)
    overdue_tasks: List[BriefItem] = Field(default_factory=list)
    important_inbox: List[BriefItem] = Field(default_factory=list)
    pending_actions: List[BriefItem] = Field(default_factory=list)
    people_waiting: List[BriefItem] = Field(default_factory=list)
    new_documents: List[BriefItem] = Field(default_factory=list)
    project_updates: List[BriefItem] = Field(default_factory=list)
    silent_ai_summary: str = ""
    recommendations: List[str] = Field(default_factory=list)
    executive_summary: str = ""


def _task_item(t: Task) -> BriefItem:
    return BriefItem(
        id=t.id,
        title=t.title,
        subtitle=(t.deadline.strftime("%d.%m %H:%M") if t.deadline else None),
        meta={"priority": t.priority, "category": t.category},
    )


def _inbox_item(i: UnifiedInboxItem) -> BriefItem:
    sender = i.sender_name or i.sender_email or i.sender_phone or "—"
    return BriefItem(
        id=i.id,
        title=(i.subject or i.body_snippet or "(без темы)")[:140],
        subtitle=f"{i.source} · {sender}",
        meta={"importance": i.importance_score, "category": i.category},
    )


def _action_item(a: AIAction) -> BriefItem:
    return BriefItem(
        id=a.id,
        title=a.title,
        subtitle=f"{a.action_type} · {a.risk_level}",
        meta={"confidence": round(float(a.confidence or 0), 2)},
    )


def _doc_item(d: Document) -> BriefItem:
    return BriefItem(
        id=d.id,
        title=d.title or d.filename,
        subtitle=d.document_type,
        meta={"status": d.status},
    )


def _project_item(p: Project) -> BriefItem:
    return BriefItem(id=p.id, title=p.name, subtitle=p.status,
                     meta={"priority": p.priority})


async def build_daily_brief(
    session: AsyncSession, user: User, *, today: Optional[date] = None,
) -> DailyBrief:
    today = today or date.today()
    now = datetime.utcnow()
    today_start = datetime.combine(today, datetime.min.time())
    today_end = today_start + timedelta(days=1)
    yesterday = now - timedelta(hours=24)

    # 1+2. Today's + overdue tasks
    res = await session.execute(
        select(Task)
        .where(Task.user_id == user.id, Task.is_done.is_(False))
        .order_by(Task.deadline.asc().nullslast())
        .limit(50)
    )
    tasks = res.scalars().all()
    urgent = [t for t in tasks if t.deadline and today_start <= t.deadline < today_end]
    overdue = [t for t in tasks if t.deadline and t.deadline < today_start]

    # 3. New important inbox (last 24h, requires action OR importance ≥ 65)
    res = await session.execute(
        select(UnifiedInboxItem)
        .where(
            UnifiedInboxItem.user_id == user.id,
            UnifiedInboxItem.created_at >= yesterday,
            or_(
                UnifiedInboxItem.category == INBOX_REQUIRES_ACTION,
                UnifiedInboxItem.importance_score >= 65,
            ),
        )
        .order_by(UnifiedInboxItem.created_at.desc())
        .limit(20)
    )
    important_inbox = res.scalars().all()

    # 4. Pending AIActions
    res = await session.execute(
        select(AIAction)
        .where(AIAction.user_id == user.id, AIAction.status.in_((AC_NEEDS_APPROVAL, AC_DRAFT)))
        .order_by(AIAction.created_at.desc())
        .limit(20)
    )
    pending_actions = res.scalars().all()

    # 5. People waiting: inbox items that look human + not yet processed
    waiting_inbox = [
        i for i in important_inbox
        if (i.sender_name or i.sender_email or i.sender_phone)
        and i.status not in (INBOX_STATUS_PROCESSED, INBOX_STATUS_ACTION_CREATED)
    ][:10]

    # 6. New documents (24h)
    res = await session.execute(
        select(Document)
        .where(Document.user_id == user.id, Document.created_at >= yesterday)
        .order_by(Document.created_at.desc())
        .limit(20)
    )
    new_docs = res.scalars().all()

    # 7. Active projects with activity in last 24h (any inbox item / action / doc)
    res = await session.execute(
        select(Project)
        .where(Project.user_id == user.id, Project.status == PROJECT_ACTIVE)
        .order_by(Project.updated_at.desc())
        .limit(20)
    )
    projects = res.scalars().all()
    active_pids = set()
    for i in important_inbox:
        if i.project_id:
            active_pids.add(i.project_id)
    for d in new_docs:
        if d.project_id:
            active_pids.add(d.project_id)
    project_updates = [p for p in projects if p.id in active_pids][:10]

    # 9. What AI handled silently — counts of inbox items handled silently in 24h
    res = await session.execute(
        select(UnifiedInboxItem)
        .where(
            UnifiedInboxItem.user_id == user.id,
            UnifiedInboxItem.created_at >= yesterday,
            UnifiedInboxItem.category == INBOX_AI_HANDLE,
        )
    )
    silent = res.scalars().all()
    silent_summary = (
        f"ИИ молча обработал {len(silent)} писем за сутки." if silent
        else "За сутки тихих обработок не было."
    )

    # 10. Recommendations (rule-based)
    recs: List[str] = []
    if overdue:
        recs.append(f"⚠️ {len(overdue)} просроченных задач — разобрать в первую очередь.")
    if pending_actions:
        recs.append(f"📥 {len(pending_actions)} действий ИИ ждут подтверждения.")
    if waiting_inbox:
        recs.append(f"💬 {len(waiting_inbox)} человек(а) ждут ответа.")
    if new_docs:
        actionable = [d for d in new_docs if d.status == DOCSTATUS_NEEDS_ACTION]
        if actionable:
            recs.append(f"📎 {len(actionable)} новых документов требуют решения (договоры/счета/акты).")
    if not recs:
        recs.append("✅ Сегодня всё под контролем. Рекомендую сфокусироваться на главном проекте.")

    # Executive summary (deterministic, no LLM)
    parts = []
    if urgent:
        parts.append(f"{len(urgent)} задач сегодня")
    if overdue:
        parts.append(f"{len(overdue)} просрочено")
    if pending_actions:
        parts.append(f"{len(pending_actions)} действий на подтверждение")
    if waiting_inbox:
        parts.append(f"{len(waiting_inbox)} ждут ответа")
    if not parts:
        exec_sum = "Доброе утро. Срочного нет — день можно посвятить главному."
    else:
        exec_sum = "Доброе утро. Главное: " + "; ".join(parts) + "."

    return DailyBrief(
        date=today,
        user_id=user.id,
        urgent_tasks=[_task_item(t) for t in urgent[:10]],
        overdue_tasks=[_task_item(t) for t in overdue[:10]],
        important_inbox=[_inbox_item(i) for i in important_inbox[:10]],
        pending_actions=[_action_item(a) for a in pending_actions[:10]],
        people_waiting=[_inbox_item(i) for i in waiting_inbox],
        new_documents=[_doc_item(d) for d in new_docs[:10]],
        project_updates=[_project_item(p) for p in project_updates],
        silent_ai_summary=silent_summary,
        recommendations=recs,
        executive_summary=exec_sum,
    )


async def build_project_brief(
    session: AsyncSession, user: User, project: Project,
) -> Dict[str, Any]:
    """Lightweight per-project brief (returns a dict, not a Pydantic model)."""
    yesterday = datetime.utcnow() - timedelta(days=14)

    res = await session.execute(
        select(UnifiedInboxItem)
        .where(
            UnifiedInboxItem.user_id == user.id,
            UnifiedInboxItem.project_id == project.id,
        )
        .order_by(UnifiedInboxItem.received_at.desc().nullslast())
        .limit(10)
    )
    inbox = res.scalars().all()

    res = await session.execute(
        select(AIAction)
        .where(
            AIAction.user_id == user.id, AIAction.project_id == project.id,
            AIAction.status.in_((AC_NEEDS_APPROVAL, AC_DRAFT)),
        )
        .order_by(AIAction.created_at.desc())
        .limit(10)
    )
    actions = res.scalars().all()

    res = await session.execute(
        select(Document)
        .where(Document.user_id == user.id, Document.project_id == project.id)
        .order_by(Document.created_at.desc())
        .limit(10)
    )
    docs = res.scalars().all()

    return {
        "project": {"id": project.id, "name": project.name, "status": project.status,
                    "priority": project.priority},
        "recent_inbox": [_inbox_item(i).model_dump() for i in inbox],
        "pending_actions": [_action_item(a).model_dump() for a in actions],
        "documents": [_doc_item(d).model_dump() for d in docs],
        "people_waiting": [
            _inbox_item(i).model_dump() for i in inbox
            if i.status not in (INBOX_STATUS_PROCESSED, INBOX_STATUS_ACTION_CREATED)
            and (i.sender_email or i.sender_phone or i.sender_name)
        ][:5],
    }
