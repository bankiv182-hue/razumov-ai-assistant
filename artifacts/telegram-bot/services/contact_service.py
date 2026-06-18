"""Contact creation + sender classification (heuristic only).

Rule of thumb: do not pollute the address book with `noreply@`, marketing
lists or system bots. Real humans get a Contact row; everything else is
either skipped or stored as a low-importance company/system profile.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from database.models import Contact, User, VIS_WORKSPACE

logger = logging.getLogger(__name__)


_NOREPLY_PATTERNS = (
    "noreply", "no-reply", "no_reply", "donotreply", "do-not-reply",
    "mailer-daemon", "postmaster", "support@", "info@",
    "newsletter", "marketing", "notification", "notifications",
    "billing@", "alerts@", "updates@", "automated",
)
_COMPANY_PATTERNS = ("@" + s for s in ("acme.", "company.", "corp.", "llc."))


def classify_sender(
    *,
    sender_name: Optional[str],
    sender_email: Optional[str],
    sender_phone: Optional[str] = None,
) -> tuple[str, bool, float]:
    """Return (sender_type, is_human, confidence).

    sender_type ∈ {human, company, system, marketing, unknown}
    """
    em = (sender_email or "").lower().strip()
    nm = (sender_name or "").lower().strip()

    if em:
        for pat in _NOREPLY_PATTERNS:
            if pat in em or pat in nm:
                if "marketing" in em or "newsletter" in em or "marketing" in nm:
                    return "marketing", False, 0.9
                return "system", False, 0.9

    if sender_phone and not em:
        # WhatsApp from a phone number: usually a human, unless the name reads
        # like a service.
        if any(p in nm for p in ("bot", "сервис", "service", "уведомлен")):
            return "system", False, 0.7
        return "human", True, 0.75

    if em:
        local, _, _ = em.partition("@")
        # Single-word lowercase local-parts that look like first names.
        if local and re.fullmatch(r"[a-z]{2,15}(\.[a-z]{2,15})?", local):
            return "human", True, 0.65
        return "company", False, 0.55

    return "unknown", False, 0.3


async def find_contact_by_email_or_phone(
    session: AsyncSession,
    user: User,
    *,
    email: Optional[str] = None,
    phone: Optional[str] = None,
) -> Optional[Contact]:
    if not email and not phone:
        return None
    q = select(Contact).where(Contact.user_id == user.id)
    if email:
        q = q.where(Contact.email == email.lower())
    elif phone:
        q = q.where(Contact.phone == phone)
    return (await session.execute(q)).scalar_one_or_none()


async def create_or_update_contact_from_sender(
    session: AsyncSession,
    user: User,
    *,
    sender_name: Optional[str] = None,
    sender_email: Optional[str] = None,
    sender_phone: Optional[str] = None,
    workspace_id: Optional[int] = None,
    skip_non_human: bool = True,
) -> Optional[Contact]:
    """Create a Contact for human senders; refresh `last_interaction_at` for
    existing rows. Returns None when the sender is system/marketing and
    `skip_non_human` is True (the default).
    """
    email = (sender_email or "").lower().strip() or None
    phone = (sender_phone or "").strip() or None
    if not email and not phone:
        return None

    sender_type, is_human, _conf = classify_sender(
        sender_name=sender_name, sender_email=email, sender_phone=phone,
    )

    existing = await find_contact_by_email_or_phone(
        session, user, email=email, phone=phone,
    )
    now = datetime.utcnow()
    if existing:
        existing.last_interaction_at = now
        existing.interaction_count = (existing.interaction_count or 0) + 1
        if sender_name and not existing.name:
            existing.name = sender_name[:255]
        await session.commit()
        return existing

    if skip_non_human and not is_human and sender_type in ("system", "marketing"):
        return None

    c = Contact(
        user_id=user.id,
        workspace_id=workspace_id,
        visibility=VIS_WORKSPACE,
        name=(sender_name or "")[:255] or None,
        email=email,
        phone=phone,
        sender_type=sender_type,
        is_human=is_human,
        importance_level="medium" if is_human else "low",
        last_interaction_at=now,
        interaction_count=1,
    )
    session.add(c)
    await session.commit()
    await session.refresh(c)
    return c


async def list_contacts(
    session: AsyncSession, user: User, limit: int = 100,
) -> list[Contact]:
    q = (
        select(Contact)
        .where(Contact.user_id == user.id)
        .order_by(Contact.last_interaction_at.desc().nullslast(), Contact.id.desc())
        .limit(limit)
    )
    return (await session.execute(q)).scalars().all()


async def link_contact_to_project(
    session: AsyncSession, contact: Contact, project_id: int,
) -> Contact:
    contact.default_project_id = project_id
    await session.commit()
    return contact
