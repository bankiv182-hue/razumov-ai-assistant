"""Action Center: lifecycle for AIAction.

Risk policy (mirrors the spec):
- Low-risk action_types may be auto-executed (`requires_approval=False`,
  status=AC_APPROVED) — but execution itself is still explicit (`execute_action`).
- High-risk action_types ALWAYS require approval (status=AC_NEEDS_APPROVAL).
- Mid-confidence link_to_project => needs_approval; high-confidence may
  be auto-executed by the caller.

Idempotency:
- `create_action` rejects duplicates of (inbox_item_id, action_type) when
  the existing row is non-terminal (draft/needs_approval/approved).
- `execute_action` is a no-op when status is already executed/cancelled/rejected.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from database.models import (
    AIAction, UnifiedInboxItem, User, Task,
    AC_DRAFT, AC_NEEDS_APPROVAL, AC_APPROVED, AC_EXECUTED, AC_REJECTED,
    AC_FAILED, AC_CANCELLED,
    RISK_LOW, RISK_MEDIUM, RISK_HIGH,
    LOW_RISK_ACTIONS, HIGH_RISK_ACTIONS, ALL_ACTION_TYPES,
    ACTION_CREATE_TASK, ACTION_LINK_TO_PROJECT, ACTION_SUMMARIZE_DOCUMENT,
    ACTION_ARCHIVE_SILENTLY, ACTION_MONITOR, ACTION_NONE,
    INBOX_STATUS_ACTION_CREATED,
)
from services.task_service import create_task

logger = logging.getLogger(__name__)


_OPEN_STATUSES = (AC_DRAFT, AC_NEEDS_APPROVAL, AC_APPROVED)


def _risk_for(action_type: str, confidence: float) -> tuple[str, bool]:
    """Return (risk_level, requires_approval)."""
    if action_type in HIGH_RISK_ACTIONS:
        return RISK_HIGH, True
    if action_type in LOW_RISK_ACTIONS:
        # link_to_project is technically low-risk but only auto-link at high conf.
        if action_type == ACTION_LINK_TO_PROJECT and confidence < 0.80:
            return RISK_LOW, True
        return RISK_LOW, False
    return RISK_MEDIUM, True


async def create_action(
    session: AsyncSession,
    user: User,
    *,
    action_type: str,
    title: str,
    description: Optional[str] = None,
    inbox_item_id: Optional[int] = None,
    source: Optional[str] = None,
    proposed_payload: Optional[Dict[str, Any]] = None,
    confidence: float = 0.5,
    reason_short: Optional[str] = None,
    project_id: Optional[int] = None,
    contact_id: Optional[int] = None,
    document_id: Optional[int] = None,
    workspace_id: Optional[int] = None,
) -> AIAction:
    if action_type not in ALL_ACTION_TYPES:
        raise ValueError(f"Unknown action_type: {action_type}")

    # Dedupe per (inbox_item_id, action_type) for open actions.
    if inbox_item_id is not None:
        existing = await session.execute(
            select(AIAction).where(
                AIAction.inbox_item_id == inbox_item_id,
                AIAction.action_type == action_type,
                AIAction.status.in_(_OPEN_STATUSES),
            )
        )
        ex = existing.scalar_one_or_none()
        if ex:
            return ex

    risk, requires_approval = _risk_for(action_type, confidence)
    initial_status = AC_APPROVED if not requires_approval else AC_NEEDS_APPROVAL

    a = AIAction(
        user_id=user.id,
        workspace_id=workspace_id,
        inbox_item_id=inbox_item_id,
        source=source,
        action_type=action_type,
        title=title.strip()[:500],
        description=description,
        proposed_payload_json=json.dumps(proposed_payload or {}, ensure_ascii=False, default=str),
        status=initial_status,
        risk_level=risk,
        confidence=max(0.0, min(1.0, float(confidence))),
        reason_short=(reason_short or "")[:500] or None,
        requires_approval=requires_approval,
        project_id=project_id,
        contact_id=contact_id,
        document_id=document_id,
    )
    session.add(a)
    await session.commit()
    await session.refresh(a)
    return a


async def list_pending_actions(
    session: AsyncSession, user: User, *, limit: int = 50,
) -> List[AIAction]:
    q = (
        select(AIAction)
        .where(AIAction.user_id == user.id)
        .where(AIAction.status.in_((AC_NEEDS_APPROVAL, AC_DRAFT)))
        .order_by(AIAction.created_at.desc())
        .limit(limit)
    )
    return (await session.execute(q)).scalars().all()


async def list_actions_by_project(
    session: AsyncSession, user: User, project_id: int, *, limit: int = 50,
) -> List[AIAction]:
    q = (
        select(AIAction)
        .where(AIAction.user_id == user.id, AIAction.project_id == project_id)
        .order_by(AIAction.created_at.desc())
        .limit(limit)
    )
    return (await session.execute(q)).scalars().all()


async def list_actions_by_inbox_item(
    session: AsyncSession, user: User, inbox_item_id: int,
) -> List[AIAction]:
    q = (
        select(AIAction)
        .where(AIAction.user_id == user.id, AIAction.inbox_item_id == inbox_item_id)
        .order_by(AIAction.created_at.desc())
    )
    return (await session.execute(q)).scalars().all()


async def get_action(
    session: AsyncSession, user: User, action_id: int,
) -> Optional[AIAction]:
    res = await session.execute(
        select(AIAction).where(AIAction.id == action_id, AIAction.user_id == user.id)
    )
    return res.scalar_one_or_none()


async def approve_action(session: AsyncSession, a: AIAction) -> AIAction:
    if a.status not in (AC_NEEDS_APPROVAL, AC_DRAFT):
        return a
    a.status = AC_APPROVED
    await session.commit()
    return a


async def reject_action(session: AsyncSession, a: AIAction) -> AIAction:
    if a.status in (AC_EXECUTED, AC_REJECTED, AC_CANCELLED):
        return a
    a.status = AC_REJECTED
    a.rejected_at = datetime.utcnow()
    await session.commit()
    return a


async def execute_action(
    session: AsyncSession, user: User, a: AIAction,
) -> AIAction:
    """Execute an approved action. No-op if already terminal.

    Currently supports a small, safe whitelist:
    - create_task → real Task
    - link_to_project → set inbox_item.project_id
    - archive_silently / monitor / none / summarize_document → mark executed
    Reply drafts and meeting scheduling are NEVER executed automatically — they
    stay needs_approval until a human handler picks them up.
    """
    if a.status in (AC_EXECUTED, AC_REJECTED, AC_CANCELLED, AC_FAILED):
        return a
    if a.status not in (AC_APPROVED,):
        # Force the caller to approve first.
        a.status = AC_FAILED
        a.error = "Action not approved"
        await session.commit()
        return a

    try:
        payload: Dict[str, Any] = {}
        if a.proposed_payload_json:
            try:
                payload = json.loads(a.proposed_payload_json) or {}
            except Exception:
                payload = {}

        if a.action_type == ACTION_CREATE_TASK:
            deadline = None
            d = payload.get("deadline")
            if d:
                try:
                    deadline = datetime.fromisoformat(str(d).replace("Z", "+00:00"))
                    if deadline.tzinfo is not None:
                        deadline = deadline.replace(tzinfo=None)
                except Exception:
                    deadline = None
            task = await create_task(
                session, user,
                title=str(payload.get("title") or a.title)[:500],
                description=payload.get("description") or a.description,
                category=payload.get("category"),
                priority=payload.get("priority") or "medium",
                deadline=deadline,
            )
            a.created_task_id = task.id
            if a.inbox_item_id:
                from services.unified_inbox_service import get_inbox_item, link_to_task
                ii = await get_inbox_item(session, user, a.inbox_item_id)
                if ii:
                    await link_to_task(session, ii, task.id)

        elif a.action_type == ACTION_LINK_TO_PROJECT:
            pid = a.project_id or payload.get("project_id")
            if pid and a.inbox_item_id:
                from services.unified_inbox_service import (
                    get_inbox_item, link_to_project,
                )
                ii = await get_inbox_item(session, user, a.inbox_item_id)
                if ii:
                    await link_to_project(session, ii, int(pid))

        elif a.action_type in (
            ACTION_ARCHIVE_SILENTLY, ACTION_MONITOR, ACTION_NONE,
            ACTION_SUMMARIZE_DOCUMENT,
        ):
            # No external side-effects; just mark executed.
            pass

        else:
            a.status = AC_FAILED
            a.error = f"Action type '{a.action_type}' is not auto-executable"
            await session.commit()
            return a

        a.status = AC_EXECUTED
        a.executed_at = datetime.utcnow()
        a.error = None
        await session.commit()
        return a
    except Exception as e:
        logger.exception("execute_action failed for id=%s", a.id)
        a.status = AC_FAILED
        a.error = str(e)[:1000]
        await session.commit()
        return a
