"""Document classification + persistence (metadata-only).

We DO NOT read PDF/DOCX/XLSX content. Classification is purely by filename
and MIME. Attachments are never executed and never sent to the LLM.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from database.models import (
    Document, User,
    DOC_CONTRACT, DOC_INVOICE, DOC_ACT, DOC_REPORT, DOC_PRESENTATION,
    DOC_STATEMENT, DOC_SCAN, DOC_ARCHIVE, DOC_OTHER, DOC_UNKNOWN,
    DOCSTATUS_NEW, DOCSTATUS_NEEDS_ACTION,
)

logger = logging.getLogger(__name__)


# Keyword → document_type. Lowercased substring match on filename + title.
_KEYWORD_RULES: List[tuple[tuple[str, ...], str]] = [
    (("contract", "agreement", "договор", "контракт", "соглашение"), DOC_CONTRACT),
    (("invoice", "bill", "счёт", "счет", "оплат"), DOC_INVOICE),
    (("act", "акт"), DOC_ACT),
    (("report", "отчет", "отчёт"), DOC_REPORT),
    (("presentation", "pitch", "презентац", "кп", "commercial proposal"), DOC_PRESENTATION),
    (("statement", "выписк"), DOC_STATEMENT),
    (("scan", "скан"), DOC_SCAN),
]

_ARCHIVE_EXT = {".zip", ".rar", ".7z", ".tar", ".gz"}
_DOCUMENT_EXT = {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx",
                 ".odt", ".ods", ".odp", ".rtf", ".txt", ".csv"}
_IMAGE_EXT = {".jpg", ".jpeg", ".png", ".heic", ".tif", ".tiff", ".webp"}

# document_types that nearly always require a human decision.
_NEEDS_ACTION_TYPES = {DOC_CONTRACT, DOC_INVOICE, DOC_ACT}


def _ext(filename: str) -> str:
    if not filename:
        return ""
    m = re.search(r"(\.[A-Za-z0-9]{1,5})$", filename)
    return m.group(1).lower() if m else ""


def classify_document_type(filename: str, mime_type: Optional[str] = None) -> str:
    """Heuristic classifier. Filename is checked first, then MIME family.

    Returns a value from `ALL_DOC_TYPES`. Never raises.
    """
    fn = (filename or "").lower()
    ext = _ext(fn)

    if ext in _ARCHIVE_EXT or (mime_type and mime_type.startswith("application/zip")):
        return DOC_ARCHIVE

    for keywords, dtype in _KEYWORD_RULES:
        if any(k in fn for k in keywords):
            return dtype

    if ext in _IMAGE_EXT or (mime_type and mime_type.startswith("image/")):
        return DOC_SCAN  # treat raw images as scans by default

    if ext in _DOCUMENT_EXT:
        return DOC_OTHER

    return DOC_UNKNOWN


def needs_action(document_type: str) -> bool:
    return document_type in _NEEDS_ACTION_TYPES


async def create_document_from_attachment(
    session: AsyncSession,
    user: User,
    *,
    filename: str,
    mime_type: Optional[str] = None,
    source: str = "email",
    source_message_id: Optional[str] = None,
    external_message_id: Optional[int] = None,
    workspace_id: Optional[int] = None,
    project_id: Optional[int] = None,
    contact_id: Optional[int] = None,
    title: Optional[str] = None,
    summary: Optional[str] = None,
    risk_flags: Optional[List[str]] = None,
) -> Document:
    """Create a Document row from attachment metadata.

    Idempotency: if a document with the same (user_id, source, source_message_id,
    filename) already exists, return it instead of duplicating.
    """
    fn = (filename or "(без названия)").strip()[:500]
    if source_message_id:
        existing_q = select(Document).where(
            Document.user_id == user.id,
            Document.source == source,
            Document.source_message_id == source_message_id,
            Document.filename == fn,
        )
        existing = (await session.execute(existing_q)).scalar_one_or_none()
        if existing:
            return existing

    dtype = classify_document_type(fn, mime_type)
    doc = Document(
        user_id=user.id,
        workspace_id=workspace_id,
        project_id=project_id,
        contact_id=contact_id,
        source=source,
        source_message_id=source_message_id,
        external_message_id=external_message_id,
        filename=fn,
        mime_type=(mime_type or "")[:128] or None,
        document_type=dtype,
        title=(title or fn)[:500],
        summary=summary,
        risk_flags_json=json.dumps(risk_flags or [], ensure_ascii=False),
        status=DOCSTATUS_NEEDS_ACTION if needs_action(dtype) else DOCSTATUS_NEW,
    )
    session.add(doc)
    try:
        await session.commit()
        await session.refresh(doc)
        return doc
    except IntegrityError:
        # Race with a concurrent ingestion process — fetch the winner.
        await session.rollback()
        if source_message_id:
            existing_q = select(Document).where(
                Document.user_id == user.id,
                Document.source == source,
                Document.source_message_id == source_message_id,
                Document.filename == fn,
            )
            existing = (await session.execute(existing_q)).scalar_one_or_none()
            if existing:
                return existing
        raise


async def list_documents(
    session: AsyncSession,
    user: User,
    *,
    project_id: Optional[int] = None,
    limit: int = 50,
) -> List[Document]:
    q = select(Document).where(Document.user_id == user.id)
    if project_id is not None:
        q = q.where(Document.project_id == project_id)
    q = q.order_by(Document.created_at.desc()).limit(limit)
    return (await session.execute(q)).scalars().all()


async def link_document_to_project(
    session: AsyncSession, doc: Document, project_id: int
) -> Document:
    doc.project_id = project_id
    await session.commit()
    return doc


def task_title_for_document(doc: Document) -> Optional[str]:
    """Suggested follow-up task title for an actionable document. None if not actionable."""
    if doc.document_type == DOC_CONTRACT:
        return f"Проверить договор: {doc.filename}"
    if doc.document_type == DOC_INVOICE:
        return f"Проверить и оплатить счёт: {doc.filename}"
    if doc.document_type == DOC_ACT:
        return f"Проверить и подписать акт: {doc.filename}"
    return None
