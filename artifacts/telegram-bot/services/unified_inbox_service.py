"""Unified Inbox: a channel-agnostic mirror of incoming messages.

This module does NOT replace ExternalMessage / WhatsAppMessage; those
remain the source of truth for raw payloads and channel-specific state.
We just project them into a single queryable table.

All `create_or_update_from_*` calls are idempotent on
(user_id, source, source_message_id).
"""
from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import Any, Iterable, List, Optional

from sqlalchemy import select, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from database.models import (
    UnifiedInboxItem, ExternalMessage, WhatsAppMessage, User,
    INBOX_REQUIRES_ACTION, INBOX_AI_HANDLE, INBOX_INFORMATION,
    INBOX_MARKETING, INBOX_NOISE, INBOX_UNKNOWN,
    INBOX_STATUS_NEW, INBOX_STATUS_TRIAGED, INBOX_STATUS_ACTION_CREATED,
    INBOX_STATUS_PROCESSED, INBOX_STATUS_IGNORED,
    TRIAGE_IMPORTANT_TASK, TRIAGE_AI_HANDLE, TRIAGE_IGNORE,
    VIS_PRIVATE,
)

logger = logging.getLogger(__name__)


def _triage_to_inbox_category(triage_category: Optional[str]) -> str:
    return {
        TRIAGE_IMPORTANT_TASK: INBOX_REQUIRES_ACTION,
        TRIAGE_AI_HANDLE: INBOX_AI_HANDLE,
        TRIAGE_IGNORE: INBOX_MARKETING,
    }.get(triage_category or "", INBOX_UNKNOWN)


async def _find(
    session: AsyncSession, user_id: int, source: str, source_message_id: Optional[str],
) -> Optional[UnifiedInboxItem]:
    if not source_message_id:
        return None
    res = await session.execute(
        select(UnifiedInboxItem).where(
            UnifiedInboxItem.user_id == user_id,
            UnifiedInboxItem.source == source,
            UnifiedInboxItem.source_message_id == source_message_id,
        )
    )
    return res.scalar_one_or_none()


async def create_or_update_from_email(
    session: AsyncSession,
    user: User,
    em: ExternalMessage,
    *,
    attachments: Optional[List[dict]] = None,
) -> UnifiedInboxItem:
    """Project an ExternalMessage (kind='email' or calendar) into the inbox."""
    source = em.source or "email"
    item = await _find(session, user.id, source, em.external_id)

    att_names = [a.get("filename", "?") for a in (attachments or [])]
    att_mimes = [a.get("mime") or a.get("mime_type") or "" for a in (attachments or [])]
    if not attachments and em.raw_metadata_json:
        try:
            meta = json.loads(em.raw_metadata_json) or {}
            att = meta.get("attachments") or []
            att_names = [a.get("filename", "?") for a in att]
            att_mimes = [a.get("mime") or a.get("mime_type") or "" for a in att]
        except Exception:
            pass

    cat = _triage_to_inbox_category(em.triage_category)
    importance = int(em.triage_importance or 0)
    snippet = (em.snippet or em.body_text or "")[:1000]

    if item is None:
        item = UnifiedInboxItem(
            user_id=user.id,
            workspace_id=em.workspace_id,
            visibility=em.visibility or VIS_PRIVATE,
            source=source,
            source_account_id=em.integration_account_id,
            source_message_id=em.external_id,
            thread_id=em.thread_id,
            sender_name=em.sender_name,
            sender_email=(em.sender_email or "").lower() or None,
            subject=(em.subject_or_title or "")[:1000],
            body_snippet=snippet,
            body_text=em.body_text,
            received_at=em.received_at or em.starts_at,
            has_attachments=bool(att_names),
            attachment_names_json=json.dumps(att_names, ensure_ascii=False) if att_names else None,
            attachment_mime_types_json=json.dumps(att_mimes, ensure_ascii=False) if att_mimes else None,
            importance_score=max(0, min(100, importance)),
            category=cat,
            status=INBOX_STATUS_TRIAGED if em.triage_category else INBOX_STATUS_NEW,
            external_message_id=em.id,
            triage_confidence=em.triage_confidence,
            triage_reason_short=(em.triage_reasoning or "")[:500] or None,
            task_id=em.task_created_id,
        )
        session.add(item)
        try:
            await session.commit()
            await session.refresh(item)
        except IntegrityError:
            await session.rollback()
            item = await _find(session, user.id, source, em.external_id)
            if item is None:
                raise
        return item

    # Refresh fields from triage if it ran after first ingestion.
    item.category = cat or item.category
    item.importance_score = max(0, min(100, importance)) or item.importance_score
    if em.triage_category:
        item.status = item.status if item.status in (
            INBOX_STATUS_PROCESSED, INBOX_STATUS_ACTION_CREATED, INBOX_STATUS_IGNORED,
        ) else INBOX_STATUS_TRIAGED
    item.triage_confidence = em.triage_confidence or item.triage_confidence
    if em.triage_reasoning and not item.triage_reason_short:
        item.triage_reason_short = em.triage_reasoning[:500]
    if em.task_created_id and not item.task_id:
        item.task_id = em.task_created_id
        item.status = INBOX_STATUS_ACTION_CREATED
    await session.commit()
    return item


async def create_or_update_from_whatsapp(
    session: AsyncSession,
    user: User,
    wm: WhatsAppMessage,
) -> UnifiedInboxItem:
    item = await _find(session, user.id, "whatsapp", wm.external_id)
    snippet = (wm.text or "")[:1000]
    has_att = bool(wm.media_url) or (wm.wa_message_type or "text") not in ("text", None, "")
    att_names = [wm.wa_message_type or "media"] if has_att else []
    att_mimes = [wm.media_mime] if wm.media_mime else []

    if item is None:
        item = UnifiedInboxItem(
            user_id=user.id,
            workspace_id=wm.workspace_id,
            visibility=wm.visibility or VIS_PRIVATE,
            source="whatsapp",
            source_account_id=wm.integration_account_id,
            source_message_id=wm.external_id,
            sender_name=wm.sender_name,
            sender_phone=wm.sender_phone or wm.sender,
            sender_external_id=wm.sender,
            body_snippet=snippet,
            body_text=wm.text,
            received_at=wm.received_at,
            has_attachments=has_att,
            attachment_names_json=json.dumps(att_names, ensure_ascii=False) if att_names else None,
            attachment_mime_types_json=json.dumps(att_mimes, ensure_ascii=False) if att_mimes else None,
            importance_score=50,  # WA messages are usually personal — moderate floor
            category=INBOX_UNKNOWN,
            status=INBOX_STATUS_NEW,
            whatsapp_message_id=wm.id,
        )
        session.add(item)
        try:
            await session.commit()
            await session.refresh(item)
        except IntegrityError:
            await session.rollback()
            item = await _find(session, user.id, "whatsapp", wm.external_id)
            if item is None:
                raise
        return item

    if not item.body_snippet and snippet:
        item.body_snippet = snippet
    if not item.body_text and wm.text:
        item.body_text = wm.text
    await session.commit()
    return item


async def create_or_update_from_telegram(
    session: AsyncSession,
    user: User,
    *,
    external_id: str,
    text: str,
    received_at: Optional[datetime] = None,
    workspace_id: Optional[int] = None,
) -> UnifiedInboxItem:
    item = await _find(session, user.id, "telegram", external_id)
    if item:
        return item
    item = UnifiedInboxItem(
        user_id=user.id,
        workspace_id=workspace_id,
        source="telegram",
        source_message_id=external_id,
        body_snippet=(text or "")[:1000],
        body_text=text,
        received_at=received_at or datetime.utcnow(),
        importance_score=50,
        category=INBOX_UNKNOWN,
        status=INBOX_STATUS_NEW,
    )
    session.add(item)
    try:
        await session.commit()
        await session.refresh(item)
    except IntegrityError:
        await session.rollback()
        item = await _find(session, user.id, "telegram", external_id)
    return item


async def list_inbox(
    session: AsyncSession,
    user: User,
    *,
    status: Optional[str] = None,
    category: Optional[str] = None,
    only_important: bool = False,
    limit: int = 50,
) -> List[UnifiedInboxItem]:
    q = select(UnifiedInboxItem).where(UnifiedInboxItem.user_id == user.id)
    if status:
        q = q.where(UnifiedInboxItem.status == status)
    if category:
        q = q.where(UnifiedInboxItem.category == category)
    if only_important:
        q = q.where(or_(
            UnifiedInboxItem.category == INBOX_REQUIRES_ACTION,
            UnifiedInboxItem.importance_score >= 65,
        ))
    q = q.order_by(
        UnifiedInboxItem.received_at.desc().nullslast(),
        UnifiedInboxItem.created_at.desc(),
    ).limit(limit)
    return (await session.execute(q)).scalars().all()


async def get_inbox_item(
    session: AsyncSession, user: User, item_id: int,
) -> Optional[UnifiedInboxItem]:
    res = await session.execute(
        select(UnifiedInboxItem).where(
            UnifiedInboxItem.id == item_id,
            UnifiedInboxItem.user_id == user.id,
        )
    )
    return res.scalar_one_or_none()


async def mark_processed(
    session: AsyncSession, item: UnifiedInboxItem,
) -> UnifiedInboxItem:
    item.status = INBOX_STATUS_PROCESSED
    item.processed_at = datetime.utcnow()
    await session.commit()
    return item


async def link_to_task(
    session: AsyncSession, item: UnifiedInboxItem, task_id: int,
) -> UnifiedInboxItem:
    item.task_id = task_id
    item.status = INBOX_STATUS_ACTION_CREATED
    await session.commit()
    return item


async def link_to_project(
    session: AsyncSession, item: UnifiedInboxItem, project_id: int,
) -> UnifiedInboxItem:
    item.project_id = project_id
    await session.commit()
    return item


async def link_to_contact(
    session: AsyncSession, item: UnifiedInboxItem, contact_id: int,
) -> UnifiedInboxItem:
    item.contact_id = contact_id
    await session.commit()
    return item
