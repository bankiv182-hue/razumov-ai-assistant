"""Persistent sender memory: important / ignored senders."""
from typing import List, Optional
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete
from database.models import SenderRule, User, ALL_RULE_TYPES, RULE_IMPORTANT, RULE_IGNORED


def _normalize(email: str) -> str:
    return (email or "").strip().lower()


async def upsert_rule(session: AsyncSession, user: User, sender_email: str, rule_type: str, notes: str = None) -> SenderRule:
    if rule_type not in ALL_RULE_TYPES:
        raise ValueError(f"rule_type must be one of {ALL_RULE_TYPES}")
    email = _normalize(sender_email)
    res = await session.execute(
        select(SenderRule).where(SenderRule.user_id == user.id, SenderRule.sender_email == email)
    )
    rule = res.scalar_one_or_none()
    if rule:
        rule.rule_type = rule_type
        if notes is not None:
            rule.notes = notes
    else:
        rule = SenderRule(user_id=user.id, sender_email=email, rule_type=rule_type, notes=notes)
        session.add(rule)
    await session.commit()
    await session.refresh(rule)
    return rule


async def remove_rule(session: AsyncSession, user: User, sender_email: str) -> bool:
    email = _normalize(sender_email)
    res = await session.execute(
        delete(SenderRule).where(SenderRule.user_id == user.id, SenderRule.sender_email == email)
    )
    await session.commit()
    return res.rowcount > 0


async def list_rules(session: AsyncSession, user: User, rule_type: str = None) -> List[SenderRule]:
    q = select(SenderRule).where(SenderRule.user_id == user.id)
    if rule_type:
        q = q.where(SenderRule.rule_type == rule_type)
    q = q.order_by(SenderRule.created_at.desc())
    res = await session.execute(q)
    return res.scalars().all()


async def lookup(session: AsyncSession, user: User, sender_email: str) -> Optional[str]:
    """Return 'important' / 'ignored' / None for the given sender."""
    email = _normalize(sender_email)
    if not email:
        return None
    res = await session.execute(
        select(SenderRule).where(SenderRule.user_id == user.id, SenderRule.sender_email == email)
    )
    rule = res.scalar_one_or_none()
    return rule.rule_type if rule else None
