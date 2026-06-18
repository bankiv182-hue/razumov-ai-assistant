"""Dossier service — analytical relationship layer.

The dossier is **not** a copy of every email or message. It is a curated
managerial overview built on top of already-stored raw rows
(ExternalMessage / WhatsAppMessage / UnifiedInboxItem / Task / Document /
AIAction). The dossier stores: a profile, AI summaries, recommended next
action, monitoring policy, and a small list of significant events.

Stage 1 (this module): internal refresh only — no LLM call, no external
web search. The summaries are deterministic so they are reliable and
testable. Stage 2 will add LLM-flavoured `executive_summary` and the
external-news / risk monitoring pipeline.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any, Iterable, List, Optional, Sequence

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from database.models import (
    AIAction, AC_NEEDS_APPROVAL, AC_DRAFT, AC_APPROVED,
    Contact, ContactDossier, DossierEvent, Document, ExternalMessage,
    Project, Task, UnifiedInboxItem, User, WhatsAppMessage,
    DOCSTATUS_NEEDS_ACTION, DOCSTATUS_NEW,
    DOSSIER_TYPE_PERSON, DOSSIER_TYPE_COMPANY, DOSSIER_TYPE_UNKNOWN,
    DOSSIER_IMPORTANCE_LOW, DOSSIER_IMPORTANCE_MEDIUM,
    DOSSIER_IMPORTANCE_HIGH, DOSSIER_IMPORTANCE_VIP,
    ALL_DOSSIER_IMPORTANCE,
    DOSSIER_STATUS_ACTIVE, DOSSIER_STATUS_PAUSED, DOSSIER_STATUS_ARCHIVED,
    DOSSIER_EVENT_MESSAGE, DOSSIER_EVENT_TASK_COMPLETED,
    DOSSIER_EVENT_DOC_RECEIVED, DOSSIER_EVENT_RELATIONSHIP_NOTE,
    DOSSIER_EVENT_OTHER, ALL_DOSSIER_EVENT_TYPES,
    INBOX_REQUIRES_ACTION, INBOX_AI_HANDLE,
    MONITORING_INTERNAL_ONLY, MONITORING_NONE, ALL_MONITORING_LEVELS,
    VIS_WORKSPACE,
)

logger = logging.getLogger(__name__)

# Stage-1 cap on how many events a refresh inserts in one run, so we never
# blow up the dossier with a hundred low-signal rows.
MAX_AUTO_EVENTS_PER_REFRESH = 25
MAX_RAW_ITEMS_SCANNED = 200


# ─── Dossier CRUD ────────────────────────────────────────────────────────────


async def get_or_create_dossier_for_contact(
    session: AsyncSession,
    user: User,
    contact: Contact,
) -> ContactDossier:
    """Return the dossier for `contact`, creating it on first access.

    Idempotent on (user_id, contact_id) — protected by the DB UNIQUE
    constraint, with an IntegrityError fallback for the rare race.
    """
    res = await session.execute(
        select(ContactDossier).where(
            ContactDossier.user_id == user.id,
            ContactDossier.contact_id == contact.id,
        )
    )
    d = res.scalar_one_or_none()
    if d is not None:
        return d

    d_type = (
        DOSSIER_TYPE_COMPANY if (contact.sender_type == "company" or contact.is_human is False)
        else DOSSIER_TYPE_PERSON if contact.is_human
        else DOSSIER_TYPE_UNKNOWN
    )
    importance = (
        contact.importance_level
        if contact.importance_level in ALL_DOSSIER_IMPORTANCE
        else DOSSIER_IMPORTANCE_MEDIUM
    )
    d = ContactDossier(
        user_id=user.id,
        workspace_id=contact.workspace_id,
        contact_id=contact.id,
        person_name=contact.name if d_type == DOSSIER_TYPE_PERSON else None,
        company_name=contact.company or (contact.name if d_type == DOSSIER_TYPE_COMPANY else None),
        dossier_type=d_type,
        importance_level=importance,
        monitoring_level=MONITORING_INTERNAL_ONLY,
        status=DOSSIER_STATUS_ACTIVE,
    )
    session.add(d)
    try:
        await session.commit()
        await session.refresh(d)
        return d
    except IntegrityError:
        await session.rollback()
        res = await session.execute(
            select(ContactDossier).where(
                ContactDossier.user_id == user.id,
                ContactDossier.contact_id == contact.id,
            )
        )
        existing = res.scalar_one_or_none()
        if existing is not None:
            return existing
        raise


async def get_or_create_dossier_for_company(
    session: AsyncSession,
    user: User,
    company_name: str,
    *,
    workspace_id: Optional[int] = None,
) -> ContactDossier:
    """Standalone company dossier (not tied to a Contact row)."""
    norm = (company_name or "").strip()
    if not norm:
        raise ValueError("company_name is required")
    res = await session.execute(
        select(ContactDossier).where(
            ContactDossier.user_id == user.id,
            ContactDossier.contact_id.is_(None),
            ContactDossier.company_name == norm,
        )
    )
    d = res.scalar_one_or_none()
    if d is not None:
        return d
    d = ContactDossier(
        user_id=user.id,
        workspace_id=workspace_id,
        company_name=norm,
        dossier_type=DOSSIER_TYPE_COMPANY,
        importance_level=DOSSIER_IMPORTANCE_MEDIUM,
        monitoring_level=MONITORING_INTERNAL_ONLY,
        status=DOSSIER_STATUS_ACTIVE,
    )
    session.add(d)
    await session.commit()
    await session.refresh(d)
    return d


async def list_dossiers(
    session: AsyncSession,
    user: User,
    *,
    include_archived: bool = False,
    limit: int = 100,
) -> List[ContactDossier]:
    q = select(ContactDossier).where(ContactDossier.user_id == user.id)
    if not include_archived:
        q = q.where(ContactDossier.status != DOSSIER_STATUS_ARCHIVED)
    q = q.order_by(
        ContactDossier.last_internal_refresh_at.desc().nullslast(),
        ContactDossier.updated_at.desc(),
    ).limit(limit)
    return (await session.execute(q)).scalars().all()


async def get_dossier(
    session: AsyncSession, user: User, dossier_id: int,
) -> Optional[ContactDossier]:
    res = await session.execute(
        select(ContactDossier).where(
            ContactDossier.id == dossier_id,
            ContactDossier.user_id == user.id,
        )
    )
    return res.scalar_one_or_none()


async def find_dossier_by_name(
    session: AsyncSession, user: User, query: str,
) -> Optional[ContactDossier]:
    """Case-insensitive substring match against person/company/contact name."""
    q = (query or "").strip()
    if not q:
        return None
    like = f"%{q.lower()}%"

    # Direct match on dossier name fields.
    res = await session.execute(
        select(ContactDossier).where(
            ContactDossier.user_id == user.id,
            ContactDossier.status != DOSSIER_STATUS_ARCHIVED,
            or_(
                ContactDossier.person_name.ilike(like),
                ContactDossier.company_name.ilike(like),
            ),
        ).limit(1)
    )
    d = res.scalar_one_or_none()
    if d is not None:
        return d

    # Try via Contact name → auto-create dossier on demand.
    res = await session.execute(
        select(Contact).where(
            Contact.user_id == user.id,
            or_(
                Contact.name.ilike(like),
                Contact.company.ilike(like),
                Contact.email.ilike(like),
            ),
        ).limit(1)
    )
    c = res.scalar_one_or_none()
    if c is not None:
        return await get_or_create_dossier_for_contact(session, user, c)
    return None


async def archive_dossier(
    session: AsyncSession, dossier: ContactDossier,
) -> ContactDossier:
    dossier.status = DOSSIER_STATUS_ARCHIVED
    await session.commit()
    return dossier


async def update_monitoring_level(
    session: AsyncSession,
    dossier: ContactDossier,
    level: str,
) -> ContactDossier:
    if level not in ALL_MONITORING_LEVELS:
        raise ValueError(f"unknown monitoring_level: {level}")
    dossier.monitoring_level = level
    await session.commit()
    return dossier


# ─── Events ─────────────────────────────────────────────────────────────────


async def add_dossier_event(
    session: AsyncSession,
    dossier: ContactDossier,
    *,
    source_type: str,
    event_type: str,
    title: str,
    summary: Optional[str] = None,
    source_id: Optional[int] = None,
    occurred_at: Optional[datetime] = None,
    importance_score: int = 50,
    project_id: Optional[int] = None,
    metadata_json: Optional[str] = None,
) -> Optional[DossierEvent]:
    """Insert a curated event. Idempotent on (dossier_id, source_type,
    source_id) when source_id is provided; manual events (no source_id)
    are not deduplicated.
    """
    if event_type not in ALL_DOSSIER_EVENT_TYPES:
        event_type = DOSSIER_EVENT_OTHER

    async def _lookup_existing() -> Optional[DossierEvent]:
        if source_id is None:
            return None
        return (await session.execute(
            select(DossierEvent).where(
                DossierEvent.dossier_id == dossier.id,
                DossierEvent.source_type == source_type,
                DossierEvent.source_id == source_id,
            )
        )).scalar_one_or_none()

    existing = await _lookup_existing()
    if existing is not None:
        return existing

    ev = DossierEvent(
        user_id=dossier.user_id,
        workspace_id=dossier.workspace_id,
        dossier_id=dossier.id,
        contact_id=dossier.contact_id,
        project_id=project_id,
        source_type=source_type,
        source_id=source_id,
        event_type=event_type,
        title=(title or "")[:500] or "(untitled)",
        summary=(summary or "")[:4000] or None,
        occurred_at=occurred_at,
        importance_score=max(0, min(100, int(importance_score))),
    )
    session.add(ev)
    try:
        await session.commit()
        await session.refresh(ev)
        return ev
    except IntegrityError:
        # Concurrent insert won the partial-unique race
        # (dossier_id, source_type, source_id). Fall back to the row that
        # the other transaction wrote.
        await session.rollback()
        existing = await _lookup_existing()
        if existing is not None:
            return existing
        raise


async def list_events(
    session: AsyncSession,
    dossier: ContactDossier,
    *,
    limit: int = 50,
) -> List[DossierEvent]:
    res = await session.execute(
        select(DossierEvent)
        .where(DossierEvent.dossier_id == dossier.id)
        .order_by(
            DossierEvent.occurred_at.desc().nullslast(),
            DossierEvent.created_at.desc(),
        )
        .limit(limit)
    )
    return res.scalars().all()


# ─── Linking helpers (idempotent) ───────────────────────────────────────────


async def link_inbox_item_to_dossier(
    session: AsyncSession,
    dossier: ContactDossier,
    item: UnifiedInboxItem,
) -> Optional[DossierEvent]:
    if dossier.contact_id is not None and item.contact_id != dossier.contact_id:
        item.contact_id = dossier.contact_id
        await session.commit()
    title = (item.subject or item.body_snippet or item.source or "Сообщение").strip()
    return await add_dossier_event(
        session, dossier,
        source_type=item.source or "manual",
        source_id=item.id,
        event_type=DOSSIER_EVENT_MESSAGE,
        title=title[:200],
        summary=(item.body_snippet or "")[:1000],
        occurred_at=item.received_at or item.created_at,
        importance_score=item.importance_score or 50,
    )


async def link_task_to_dossier(
    session: AsyncSession,
    dossier: ContactDossier,
    task: Task,
) -> Optional[DossierEvent]:
    return await add_dossier_event(
        session, dossier,
        source_type="task",
        source_id=task.id,
        event_type=(
            DOSSIER_EVENT_TASK_COMPLETED if getattr(task, "is_done", False) else "task_created"
        ),
        title=task.title or "(задача без названия)",
        summary=(task.description or "")[:1000],
        occurred_at=task.deadline or task.created_at,
        importance_score=70 if task.priority in ("high", "urgent") else 50,
    )


async def link_document_to_dossier(
    session: AsyncSession,
    dossier: ContactDossier,
    document: Document,
) -> Optional[DossierEvent]:
    return await add_dossier_event(
        session, dossier,
        source_type="document",
        source_id=document.id,
        event_type=DOSSIER_EVENT_DOC_RECEIVED,
        title=(document.filename or "Документ")[:200],
        summary=(document.summary or document.document_type or "")[:500],
        occurred_at=document.created_at,
        importance_score=70 if document.status == DOCSTATUS_NEEDS_ACTION else 50,
    )


# ─── Internal refresh ────────────────────────────────────────────────────────


def _norm_email(s: Optional[str]) -> Optional[str]:
    return (s or "").strip().lower() or None


def _norm_phone(s: Optional[str]) -> Optional[str]:
    if not s:
        return None
    return "".join(ch for ch in s if ch.isdigit()) or None


async def _collect_inbox_for_contact(
    session: AsyncSession, user: User, contact: Optional[Contact],
) -> List[UnifiedInboxItem]:
    if contact is None:
        return []
    email = _norm_email(contact.email)
    phone = _norm_phone(contact.phone)
    conds = [UnifiedInboxItem.contact_id == contact.id]
    if email:
        conds.append(UnifiedInboxItem.sender_email == email)
    if phone:
        conds.append(UnifiedInboxItem.sender_phone == phone)
    q = (
        select(UnifiedInboxItem)
        .where(UnifiedInboxItem.user_id == user.id, or_(*conds))
        .order_by(UnifiedInboxItem.received_at.desc().nullslast(),
                  UnifiedInboxItem.created_at.desc())
        .limit(MAX_RAW_ITEMS_SCANNED)
    )
    return (await session.execute(q)).scalars().all()


async def _collect_open_actions_for_contact(
    session: AsyncSession, user: User, contact: Optional[Contact],
) -> List[AIAction]:
    if contact is None:
        return []
    q = (
        select(AIAction).where(
            AIAction.user_id == user.id,
            AIAction.contact_id == contact.id,
            AIAction.status.in_((AC_NEEDS_APPROVAL, AC_DRAFT, AC_APPROVED)),
        )
        .order_by(AIAction.created_at.desc())
        .limit(20)
    )
    return (await session.execute(q)).scalars().all()


async def _collect_documents_for_contact(
    session: AsyncSession, user: User, contact: Optional[Contact],
) -> List[Document]:
    """Documents are linked via Project (Contact.default_project_id)
    in stage 1 — Document doesn't carry contact_id directly."""
    if contact is None or not contact.default_project_id:
        return []
    q = (
        select(Document).where(
            Document.user_id == user.id,
            Document.project_id == contact.default_project_id,
        )
        .order_by(Document.created_at.desc())
        .limit(20)
    )
    return (await session.execute(q)).scalars().all()


def _summarise_relationship(
    contact: Optional[Contact],
    inbox_items: Sequence[UnifiedInboxItem],
) -> str:
    if not inbox_items and contact is None:
        return "Пока нет данных о взаимодействии."
    channels = sorted({(i.source or "other") for i in inbox_items})
    last = inbox_items[0] if inbox_items else None
    parts: list[str] = []
    if contact and contact.company:
        parts.append(f"Компания: {contact.company}.")
    if contact and contact.role:
        parts.append(f"Роль: {contact.role}.")
    parts.append(f"Всего касаний во входящих: {len(inbox_items)}.")
    if channels:
        parts.append("Каналы: " + ", ".join(channels) + ".")
    if last and last.received_at:
        parts.append(f"Последний контакт: {last.received_at.strftime('%d.%m.%Y %H:%M')}.")
    return " ".join(parts)


def _summarise_open_questions(
    inbox_items: Sequence[UnifiedInboxItem],
    actions: Sequence[AIAction],
) -> str:
    open_inbox = [i for i in inbox_items if i.category == INBOX_REQUIRES_ACTION][:3]
    bullets: list[str] = []
    for i in open_inbox:
        s = (i.subject or i.body_snippet or "").strip()
        if s:
            bullets.append(f"• {s[:140]}")
    for a in actions[:3]:
        bullets.append(f"• {a.title[:140]} (ИИ-действие, ждёт подтверждения)")
    if not bullets:
        return "Открытых вопросов не обнаружено."
    return "\n".join(bullets)


def _summarise_last_interaction(
    inbox_items: Sequence[UnifiedInboxItem],
) -> str:
    if not inbox_items:
        return "Нет недавних сообщений."
    parts: list[str] = []
    for i in inbox_items[:3]:
        when = i.received_at.strftime("%d.%m %H:%M") if i.received_at else "—"
        snippet = (i.subject or i.body_snippet or "").strip()
        parts.append(f"{when} · {i.source or 'channel'} · {snippet[:160]}")
    return "\n".join(parts)


def _executive_summary(
    contact: Optional[Contact],
    inbox_items: Sequence[UnifiedInboxItem],
    actions: Sequence[AIAction],
    documents: Sequence[Document],
) -> str:
    name = (contact.name if contact else None) or "Контакт"
    company = (contact.company if contact else None)
    head = name + (f" ({company})" if company else "")
    inbox_n = len(inbox_items)
    actions_n = len(actions)
    docs_pending = sum(1 for d in documents if d.status == DOCSTATUS_NEEDS_ACTION)
    return (
        f"{head}: {inbox_n} касаний, {actions_n} ИИ-действий ждут подтверждения, "
        f"{docs_pending} документов на разбор."
    )


def _recommended_action(
    inbox_items: Sequence[UnifiedInboxItem],
    actions: Sequence[AIAction],
    documents: Sequence[Document],
) -> Optional[str]:
    for a in actions:
        if a.status == AC_NEEDS_APPROVAL:
            return f"Подтвердить ИИ-действие: {a.title[:200]}"
    for d in documents:
        if d.status == DOCSTATUS_NEEDS_ACTION:
            return f"Разобрать документ: {d.filename[:200]}"
    for i in inbox_items:
        if i.category == INBOX_REQUIRES_ACTION:
            return f"Ответить во входящих: {(i.subject or i.body_snippet or '')[:200]}"
    return None


async def refresh_dossier_internal(
    session: AsyncSession,
    user: User,
    dossier: ContactDossier,
) -> ContactDossier:
    """Recompute internal summaries + insert curated events.

    Deterministic, no LLM. Safe to call repeatedly. Stage-2 will add an
    optional LLM upgrade for `executive_summary` / `recommended_next_action`
    on top of the data already gathered here.
    """
    contact: Optional[Contact] = None
    if dossier.contact_id is not None:
        contact = (await session.execute(
            select(Contact).where(
                Contact.id == dossier.contact_id,
                Contact.user_id == user.id,
            )
        )).scalar_one_or_none()

    inbox_items = await _collect_inbox_for_contact(session, user, contact)
    actions = await _collect_open_actions_for_contact(session, user, contact)
    documents = await _collect_documents_for_contact(session, user, contact)

    dossier.relationship_summary = _summarise_relationship(contact, inbox_items)
    dossier.open_questions_summary = _summarise_open_questions(inbox_items, actions)
    dossier.last_interaction_summary = _summarise_last_interaction(inbox_items)
    dossier.executive_summary = _executive_summary(contact, inbox_items, actions, documents)
    dossier.recommended_next_action = _recommended_action(inbox_items, actions, documents)
    dossier.last_internal_refresh_at = datetime.utcnow()

    # Curate events: only add the most important inbox items (≥65) and
    # documents that need action. This deliberately ignores marketing /
    # noise and never copies the whole conversation.
    inserted = 0
    for i in inbox_items:
        if inserted >= MAX_AUTO_EVENTS_PER_REFRESH:
            break
        if (i.importance_score or 0) < 65 and i.category != INBOX_REQUIRES_ACTION:
            continue
        title = (i.subject or i.body_snippet or "Сообщение")[:200]
        ev = await add_dossier_event(
            session, dossier,
            source_type=i.source or "manual",
            source_id=i.id,
            event_type=DOSSIER_EVENT_MESSAGE,
            title=title,
            summary=(i.body_snippet or "")[:500],
            occurred_at=i.received_at or i.created_at,
            importance_score=i.importance_score or 60,
        )
        if ev is not None:
            inserted += 1

    for d in documents:
        if inserted >= MAX_AUTO_EVENTS_PER_REFRESH:
            break
        ev = await add_dossier_event(
            session, dossier,
            source_type="document",
            source_id=d.id,
            event_type=DOSSIER_EVENT_DOC_RECEIVED,
            title=(d.filename or "Документ")[:200],
            summary=(d.summary or d.document_type or "")[:500],
            occurred_at=d.created_at,
            importance_score=70 if d.status == DOCSTATUS_NEEDS_ACTION else 50,
        )
        if ev is not None:
            inserted += 1

    await session.commit()
    await session.refresh(dossier)
    return dossier


# ─── Brief (read-only assemble for handlers / API) ───────────────────────────


async def get_dossier_brief(
    session: AsyncSession,
    user: User,
    dossier: ContactDossier,
    *,
    events_limit: int = 10,
) -> dict:
    contact = None
    if dossier.contact_id is not None:
        contact = (await session.execute(
            select(Contact).where(
                Contact.id == dossier.contact_id,
                Contact.user_id == user.id,
            )
        )).scalar_one_or_none()
    events = await list_events(session, dossier, limit=events_limit)
    return {
        "id": dossier.id,
        "person_name": dossier.person_name,
        "company_name": dossier.company_name,
        "dossier_type": dossier.dossier_type,
        "importance_level": dossier.importance_level,
        "monitoring_level": dossier.monitoring_level,
        "status": dossier.status,
        "executive_summary": dossier.executive_summary,
        "relationship_summary": dossier.relationship_summary,
        "open_questions_summary": dossier.open_questions_summary,
        "last_interaction_summary": dossier.last_interaction_summary,
        "recommended_next_action": dossier.recommended_next_action,
        "last_internal_refresh_at": (
            dossier.last_internal_refresh_at.isoformat()
            if dossier.last_internal_refresh_at else None
        ),
        "contact": (
            {
                "id": contact.id, "name": contact.name, "company": contact.company,
                "email": contact.email, "phone": contact.phone, "role": contact.role,
                "importance_level": contact.importance_level,
            } if contact else None
        ),
        "events": [
            {
                "id": e.id, "source_type": e.source_type,
                "source_id": e.source_id, "event_type": e.event_type,
                "title": e.title, "summary": e.summary,
                "occurred_at": e.occurred_at.isoformat() if e.occurred_at else None,
                "importance_score": e.importance_score,
            } for e in events
        ],
    }
