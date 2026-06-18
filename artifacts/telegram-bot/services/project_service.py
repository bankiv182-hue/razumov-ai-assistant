"""Project CRUD + heuristic linker.

Heuristic-first: we look for project name / aliases / contact's
default_project_id in the inbound text BEFORE asking the LLM. Only when
the heuristic is unsure does the caller need to fall back to a model
call (kept out of this module to avoid LLM coupling).
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from database.models import (
    Contact, Project, User,
    PROJECT_ACTIVE, PROJECT_ARCHIVED, VIS_WORKSPACE,
)

logger = logging.getLogger(__name__)


class ProjectLinkResult(BaseModel):
    """Output of the project linker (also used by the AIAction payload)."""
    model_config = ConfigDict(extra="ignore")

    project_id: Optional[int] = None
    project_name: Optional[str] = None
    confidence: float = Field(0.0, ge=0.0, le=1.0)
    should_link: bool = False
    should_create_project_candidate: bool = False
    project_candidate_name: Optional[str] = None
    reason_short: str = ""
    matched_keywords: List[str] = Field(default_factory=list)


# Confidence thresholds from the spec.
AUTO_LINK_THRESHOLD = 0.80
NEEDS_APPROVAL_THRESHOLD = 0.55


def _aliases(p: Project) -> List[str]:
    out = [p.name]
    if p.aliases_json:
        try:
            extra = json.loads(p.aliases_json) or []
            out.extend(str(x) for x in extra if x)
        except Exception:
            pass
    return [a.strip() for a in out if a and a.strip()]


def _normalize(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").lower()).strip()


async def create_project(
    session: AsyncSession,
    user: User,
    *,
    name: str,
    description: Optional[str] = None,
    workspace_id: Optional[int] = None,
    aliases: Optional[List[str]] = None,
    tags: Optional[List[str]] = None,
    priority: str = "medium",
) -> Project:
    p = Project(
        user_id=user.id,
        workspace_id=workspace_id,
        visibility=VIS_WORKSPACE,
        name=name.strip()[:255],
        description=description,
        status=PROJECT_ACTIVE,
        priority=priority,
        aliases_json=json.dumps(aliases or [], ensure_ascii=False),
        tags_json=json.dumps(tags or [], ensure_ascii=False),
    )
    session.add(p)
    await session.commit()
    await session.refresh(p)
    return p


async def list_projects(
    session: AsyncSession,
    user: User,
    *,
    include_archived: bool = False,
    limit: int = 200,
) -> List[Project]:
    q = select(Project).where(Project.user_id == user.id)
    if not include_archived:
        q = q.where(Project.status != PROJECT_ARCHIVED)
    q = q.order_by(Project.updated_at.desc()).limit(limit)
    return (await session.execute(q)).scalars().all()


async def find_project_by_name(
    session: AsyncSession, user: User, name: str
) -> Optional[Project]:
    if not name:
        return None
    nm = name.strip()
    res = await session.execute(
        select(Project).where(
            Project.user_id == user.id,
            func.lower(Project.name) == nm.lower(),
        )
    )
    p = res.scalar_one_or_none()
    if p:
        return p
    # Fallback: substring + alias scan in Python (small list per user).
    projects = await list_projects(session, user, include_archived=True)
    nm_low = nm.lower()
    for p in projects:
        for alias in _aliases(p):
            if nm_low == alias.lower() or nm_low in alias.lower() or alias.lower() in nm_low:
                return p
    return None


def _heuristic_link(
    projects: List[Project],
    *,
    subject: str,
    body: str,
    sender_default_project_id: Optional[int] = None,
) -> ProjectLinkResult:
    """Pure-Python heuristic. Returns confidence 0–1."""
    text = _normalize(f"{subject} \n {body}")
    if not text:
        return ProjectLinkResult(reason_short="Пустой текст")

    best: Optional[tuple[Project, float, List[str]]] = None
    for p in projects:
        if p.status == PROJECT_ARCHIVED:
            continue
        matched: List[str] = []
        score = 0.0
        for alias in _aliases(p):
            al = alias.lower()
            if not al or len(al) < 3:
                continue
            if re.search(rf"\b{re.escape(al)}\b", text):
                matched.append(alias)
                score = max(score, 0.85)
            elif al in text:
                matched.append(alias)
                score = max(score, 0.65)
        if score > 0 and (best is None or score > best[1]):
            best = (p, score, matched)

    if best:
        p, score, matched = best
        # Boost when the contact's default project also matches.
        if sender_default_project_id and sender_default_project_id == p.id:
            score = min(1.0, score + 0.10)
        return ProjectLinkResult(
            project_id=p.id,
            project_name=p.name,
            confidence=round(score, 2),
            should_link=score >= AUTO_LINK_THRESHOLD,
            reason_short=f"Совпало по словам: {', '.join(matched[:5])}",
            matched_keywords=matched[:10],
        )

    if sender_default_project_id:
        # No textual match but the contact has a default project — soft suggestion.
        res = next((p for p in projects if p.id == sender_default_project_id), None)
        if res:
            return ProjectLinkResult(
                project_id=res.id,
                project_name=res.name,
                confidence=0.60,
                should_link=False,
                reason_short="Контакт обычно пишет по этому проекту",
            )

    return ProjectLinkResult(reason_short="Совпадений не найдено")


async def suggest_project_for_inbox_item(
    session: AsyncSession,
    user: User,
    *,
    subject: str,
    body: str,
    sender_email: Optional[str] = None,
    sender_phone: Optional[str] = None,
) -> ProjectLinkResult:
    """Cheap heuristic only (no LLM call). Caller may escalate later."""
    projects = await list_projects(session, user, include_archived=False)
    sender_default_pid: Optional[int] = None
    if sender_email or sender_phone:
        cq = select(Contact).where(Contact.user_id == user.id)
        contacts = (await session.execute(cq)).scalars().all()
        for c in contacts:
            if sender_email and c.email and c.email.lower() == sender_email.lower():
                sender_default_pid = c.default_project_id
                break
            if sender_phone and c.phone and c.phone == sender_phone:
                sender_default_pid = c.default_project_id
                break
    return _heuristic_link(
        projects, subject=subject or "", body=body or "",
        sender_default_project_id=sender_default_pid,
    )


async def link_inbox_item_to_project(
    session: AsyncSession, inbox_item, project_id: int
):
    inbox_item.project_id = project_id
    await session.commit()
    return inbox_item


async def archive_project(session: AsyncSession, project: Project) -> Project:
    project.status = PROJECT_ARCHIVED
    await session.commit()
    return project
