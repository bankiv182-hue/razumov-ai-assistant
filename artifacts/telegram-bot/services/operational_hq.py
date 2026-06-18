"""Bridge between legacy ingestion (ExternalMessage / WhatsAppMessage) and
the operational-HQ stack (UnifiedInboxItem / Project / Contact / Document /
AIAction).

Everything here is best-effort and idempotent. Callers wrap us in
try/except so a failure here NEVER affects email or WhatsApp delivery.
"""
from __future__ import annotations

import json
import logging
from typing import Any, List, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from database.models import (
    AIAction, ExternalMessage, UnifiedInboxItem, User, WhatsAppMessage,
    ACTION_CREATE_TASK, ACTION_LINK_TO_PROJECT, ACTION_SUMMARIZE_DOCUMENT,
    INBOX_REQUIRES_ACTION, INBOX_AI_HANDLE,
    INBOX_STATUS_ACTION_CREATED, INBOX_STATUS_TRIAGED,
    DOCSTATUS_NEEDS_ACTION,
)
from services.action_center_service import create_action
from services.contact_service import create_or_update_contact_from_sender
from services.document_service import (
    create_document_from_attachment, task_title_for_document, needs_action,
)
from services.project_service import (
    AUTO_LINK_THRESHOLD, NEEDS_APPROVAL_THRESHOLD,
    suggest_project_for_inbox_item,
)
from services.unified_inbox_service import (
    create_or_update_from_email, create_or_update_from_whatsapp,
    link_to_contact, link_to_project,
)

logger = logging.getLogger(__name__)


def _attachments_from(em: ExternalMessage, item: Any | None) -> List[dict]:
    if item is not None and getattr(item, "attachments", None):
        return list(item.attachments)
    if em.raw_metadata_json:
        try:
            meta = json.loads(em.raw_metadata_json) or {}
            return list(meta.get("attachments") or [])
        except Exception:
            return []
    return []


async def mirror_email_to_hq(
    session: AsyncSession,
    user: User,
    em: ExternalMessage,
    *,
    item: Any | None = None,
) -> Optional[UnifiedInboxItem]:
    """Mirror an email/calendar ExternalMessage into the unified inbox and
    spin off contact / project / document linkage + a needs_approval AIAction
    for low-confidence project links.
    """
    attachments = _attachments_from(em, item)

    inbox = await create_or_update_from_email(session, user, em, attachments=attachments)

    # Contact (skip system/marketing senders).
    if em.sender_email or em.sender_name:
        contact = await create_or_update_contact_from_sender(
            session, user,
            sender_name=em.sender_name,
            sender_email=em.sender_email,
            workspace_id=em.workspace_id,
        )
        if contact and not inbox.contact_id:
            await link_to_contact(session, inbox, contact.id)

    # Project linker (heuristic only — never auto-link below threshold).
    try:
        link = await suggest_project_for_inbox_item(
            session, user,
            subject=em.subject_or_title or "",
            body=em.body_text or em.snippet or "",
            sender_email=em.sender_email,
        )
        if link.project_id and link.confidence >= AUTO_LINK_THRESHOLD:
            await link_to_project(session, inbox, link.project_id)
        elif link.project_id and link.confidence >= NEEDS_APPROVAL_THRESHOLD:
            await create_action(
                session, user,
                action_type=ACTION_LINK_TO_PROJECT,
                title=f"Связать с проектом «{link.project_name}»",
                inbox_item_id=inbox.id,
                source=em.source,
                proposed_payload={"project_id": link.project_id},
                confidence=link.confidence,
                reason_short=link.reason_short,
                project_id=link.project_id,
                workspace_id=em.workspace_id,
            )
    except Exception as e:
        logger.warning("project linker failed em=%s: %s", em.id, type(e).__name__)

    # Documents from attachments. NEVER read content, only metadata.
    for att in attachments[:10]:
        filename = (att.get("filename") or "").strip()
        if not filename:
            continue
        mime = att.get("mime") or att.get("mime_type")
        try:
            doc = await create_document_from_attachment(
                session, user,
                filename=filename, mime_type=mime,
                source="email", source_message_id=em.external_id,
                external_message_id=em.id,
                workspace_id=em.workspace_id,
                project_id=inbox.project_id,
            )
            if not inbox.document_id:
                inbox.document_id = doc.id
                await session.commit()
            if doc.status == DOCSTATUS_NEEDS_ACTION:
                title = task_title_for_document(doc) or f"Проверить документ: {doc.filename}"
                await create_action(
                    session, user,
                    action_type=ACTION_CREATE_TASK,
                    title=title,
                    inbox_item_id=inbox.id,
                    source=em.source,
                    proposed_payload={
                        "title": title,
                        "category": "Документы",
                        "priority": "high",
                        "description": f"Документ: {doc.filename} (тип: {doc.document_type})",
                    },
                    confidence=0.9,
                    reason_short=f"Документ типа {doc.document_type}",
                    document_id=doc.id,
                    workspace_id=em.workspace_id,
                )
        except Exception as e:
            logger.warning("doc create failed em=%s file=%s: %s",
                           em.id, filename, type(e).__name__)

    # If a Task was already created by triage, mirror that link.
    if em.task_created_id and not inbox.task_id:
        inbox.task_id = em.task_created_id
        inbox.status = INBOX_STATUS_ACTION_CREATED
        await session.commit()

    return inbox


async def mirror_whatsapp_to_hq(
    session: AsyncSession,
    user: User,
    wa: WhatsAppMessage,
) -> Optional[UnifiedInboxItem]:
    inbox = await create_or_update_from_whatsapp(session, user, wa)

    if wa.sender_phone or wa.sender_name:
        contact = await create_or_update_contact_from_sender(
            session, user,
            sender_name=wa.sender_name,
            sender_phone=wa.sender_phone or wa.sender,
            workspace_id=wa.workspace_id,
        )
        if contact and not inbox.contact_id:
            await link_to_contact(session, inbox, contact.id)

    try:
        link = await suggest_project_for_inbox_item(
            session, user,
            subject=(wa.text or "")[:200],
            body=wa.text or "",
            sender_phone=wa.sender_phone or wa.sender,
        )
        if link.project_id and link.confidence >= AUTO_LINK_THRESHOLD:
            await link_to_project(session, inbox, link.project_id)
    except Exception as e:
        logger.warning("project linker failed wa=%s: %s", wa.id, type(e).__name__)

    return inbox
