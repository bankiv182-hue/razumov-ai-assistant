"""
Workspace, membership and invitation services.

Hand-rolled (no Alembic dependency); operates on the additive schema introduced
by `database/migration.py`. Every existing user already owns a personal
workspace after the migration runs, so every helper here is safe to call from
any handler / route without breaking legacy single-user flows.
"""
from __future__ import annotations

import secrets
from datetime import datetime, timedelta
from typing import Optional, Sequence

from sqlalchemy import select, and_
from sqlalchemy.ext.asyncio import AsyncSession

from database.models import (
    User, Workspace, WorkspaceMember, Invitation,
    ROLE_OWNER, ROLE_ASSISTANT, ROLE_MEMBER, ROLE_VIEWER, ALL_ROLES,
    MEMBERSHIP_ACTIVE, MEMBERSHIP_PENDING, MEMBERSHIP_REMOVED,
    INVITE_PENDING, INVITE_ACCEPTED, INVITE_REVOKED, INVITE_EXPIRED,
)

INVITE_TTL_DAYS = 14


# ── Workspace lookup / creation ──────────────────────────────────────────────
async def get_personal_workspace(session: AsyncSession, user: User) -> Workspace:
    """Return the user's personal workspace, creating it if missing."""
    res = await session.execute(
        select(Workspace).where(
            Workspace.owner_user_id == user.id,
            Workspace.is_personal.is_(True),
        ).order_by(Workspace.id.asc())
    )
    ws = res.scalars().first()
    if ws:
        return ws

    ws = Workspace(
        owner_user_id=user.id,
        name=f"{user.first_name or user.username or 'User'}'s workspace",
        slug=f"u{user.id}-{secrets.token_hex(3)}",
        is_personal=True,
    )
    session.add(ws)
    await session.commit()
    await session.refresh(ws)

    # Owner membership
    session.add(WorkspaceMember(
        workspace_id=ws.id,
        user_id=user.id,
        role=ROLE_OWNER,
        status=MEMBERSHIP_ACTIVE,
        joined_at=datetime.utcnow(),
    ))
    await session.commit()
    return ws


async def list_user_workspaces(session: AsyncSession, user: User) -> list[tuple[Workspace, str]]:
    """Return [(workspace, role)] for every workspace the user actively belongs to."""
    res = await session.execute(
        select(Workspace, WorkspaceMember.role).join(
            WorkspaceMember, WorkspaceMember.workspace_id == Workspace.id
        ).where(
            WorkspaceMember.user_id == user.id,
            WorkspaceMember.status == MEMBERSHIP_ACTIVE,
        ).order_by(Workspace.id.asc())
    )
    return [(w, r) for (w, r) in res.all()]


async def get_membership(
    session: AsyncSession, *, workspace_id: int, user_id: int
) -> Optional[WorkspaceMember]:
    res = await session.execute(
        select(WorkspaceMember).where(
            WorkspaceMember.workspace_id == workspace_id,
            WorkspaceMember.user_id == user_id,
            WorkspaceMember.status == MEMBERSHIP_ACTIVE,
        )
    )
    return res.scalar_one_or_none()


async def get_workspace(session: AsyncSession, workspace_id: int) -> Optional[Workspace]:
    res = await session.execute(select(Workspace).where(Workspace.id == workspace_id))
    return res.scalar_one_or_none()


# ── Members ──────────────────────────────────────────────────────────────────
async def list_members(session: AsyncSession, workspace_id: int) -> list[tuple[WorkspaceMember, User]]:
    res = await session.execute(
        select(WorkspaceMember, User).join(User, User.id == WorkspaceMember.user_id).where(
            WorkspaceMember.workspace_id == workspace_id,
            WorkspaceMember.status != MEMBERSHIP_REMOVED,
        ).order_by(WorkspaceMember.id.asc())
    )
    return [(m, u) for (m, u) in res.all()]


async def update_member_role(
    session: AsyncSession, *, member_id: int, workspace_id: int, role: str
) -> Optional[WorkspaceMember]:
    if role not in ALL_ROLES:
        return None
    res = await session.execute(
        select(WorkspaceMember).where(
            WorkspaceMember.id == member_id,
            WorkspaceMember.workspace_id == workspace_id,
        )
    )
    m = res.scalar_one_or_none()
    if not m:
        return None
    # don't downgrade the workspace owner via this helper
    ws = await get_workspace(session, workspace_id)
    if ws and ws.owner_user_id == m.user_id and role != ROLE_OWNER:
        return None
    m.role = role
    m.updated_at = datetime.utcnow()
    await session.commit()
    await session.refresh(m)
    return m


async def remove_member(
    session: AsyncSession, *, member_id: int, workspace_id: int
) -> bool:
    res = await session.execute(
        select(WorkspaceMember).where(
            WorkspaceMember.id == member_id,
            WorkspaceMember.workspace_id == workspace_id,
        )
    )
    m = res.scalar_one_or_none()
    if not m:
        return False
    ws = await get_workspace(session, workspace_id)
    if ws and ws.owner_user_id == m.user_id:
        return False  # cannot remove owner
    m.status = MEMBERSHIP_REMOVED
    m.updated_at = datetime.utcnow()
    await session.commit()
    return True


# ── Invitations ──────────────────────────────────────────────────────────────
async def create_invitation(
    session: AsyncSession,
    *,
    workspace_id: int,
    invited_by_user_id: int,
    role: str = ROLE_ASSISTANT,
    email: Optional[str] = None,
    phone: Optional[str] = None,
    telegram_id: Optional[int] = None,
    ttl_days: int = INVITE_TTL_DAYS,
) -> Invitation:
    if role not in ALL_ROLES or role == ROLE_OWNER:
        raise ValueError("invalid role for invitation")
    inv = Invitation(
        workspace_id=workspace_id,
        invited_by_user_id=invited_by_user_id,
        role=role,
        email=(email or None),
        phone=(phone or None),
        telegram_id=telegram_id,
        token=secrets.token_urlsafe(24),
        status=INVITE_PENDING,
        expires_at=datetime.utcnow() + timedelta(days=ttl_days),
    )
    session.add(inv)
    await session.commit()
    await session.refresh(inv)
    return inv


async def list_invitations(
    session: AsyncSession, workspace_id: int, only_pending: bool = True
) -> Sequence[Invitation]:
    stmt = select(Invitation).where(Invitation.workspace_id == workspace_id)
    if only_pending:
        stmt = stmt.where(Invitation.status == INVITE_PENDING)
    stmt = stmt.order_by(Invitation.id.desc())
    res = await session.execute(stmt)
    return res.scalars().all()


async def revoke_invitation(session: AsyncSession, *, invitation_id: int, workspace_id: int) -> bool:
    res = await session.execute(
        select(Invitation).where(
            Invitation.id == invitation_id,
            Invitation.workspace_id == workspace_id,
            Invitation.status == INVITE_PENDING,
        )
    )
    inv = res.scalar_one_or_none()
    if not inv:
        return False
    inv.status = INVITE_REVOKED
    await session.commit()
    return True


def _norm(s: Optional[str]) -> str:
    return (s or "").strip().lower()


async def accept_invitation(
    session: AsyncSession, *, token: str, accepting_user: User
) -> Optional[WorkspaceMember]:
    res = await session.execute(
        select(Invitation).where(
            Invitation.token == token,
            Invitation.status == INVITE_PENDING,
        )
    )
    inv = res.scalar_one_or_none()
    if not inv:
        return None
    if inv.expires_at and inv.expires_at < datetime.utcnow():
        inv.status = INVITE_EXPIRED
        await session.commit()
        return None

    # ── Recipient binding ──────────────────────────────────────────────────
    # Whichever identifiers were specified at creation time MUST match the
    # accepting user; tokens are not transferable across identities.
    if inv.telegram_id and accepting_user.telegram_id != inv.telegram_id:
        return None
    if inv.email:
        user_email = _norm(getattr(accepting_user, "email", None))
        if not user_email or user_email != _norm(inv.email):
            return None
    # `phone` invites cannot be auto-validated because users have no phone
    # field on the platform. Treat them as identity-bound to be claimed via
    # an out-of-band confirmation flow; reject acceptance through this path.
    if inv.phone and not (inv.telegram_id or inv.email):
        return None

    # ── Owner invariant ────────────────────────────────────────────────────
    # Never let invitation acceptance demote (or change the role of) the
    # workspace owner. Owners can only be transferred via an explicit flow.
    ws = await get_workspace(session, inv.workspace_id)
    if ws and ws.owner_user_id == accepting_user.id and inv.role != ROLE_OWNER:
        # Mark accepted (idempotent) but do not touch the owner membership.
        inv.status = INVITE_ACCEPTED
        inv.accepted_by_user_id = accepting_user.id
        inv.accepted_at = datetime.utcnow()
        await session.commit()
        return await get_membership(
            session, workspace_id=inv.workspace_id, user_id=accepting_user.id
        )

    # ── Membership upsert (status-agnostic to avoid UNIQUE collisions) ─────
    res2 = await session.execute(
        select(WorkspaceMember).where(
            WorkspaceMember.workspace_id == inv.workspace_id,
            WorkspaceMember.user_id == accepting_user.id,
        )
    )
    existing = res2.scalar_one_or_none()
    now = datetime.utcnow()
    if existing:
        # Reactivate (handles previously removed / pending rows) and apply
        # the invited role unless that would demote the workspace owner.
        if not (ws and ws.owner_user_id == accepting_user.id and existing.role == ROLE_OWNER):
            existing.role = inv.role
        existing.status = MEMBERSHIP_ACTIVE
        existing.invited_by_user_id = inv.invited_by_user_id
        existing.invited_at = existing.invited_at or inv.created_at
        existing.joined_at = existing.joined_at or now
        existing.updated_at = now
        membership = existing
    else:
        membership = WorkspaceMember(
            workspace_id=inv.workspace_id,
            user_id=accepting_user.id,
            role=inv.role,
            status=MEMBERSHIP_ACTIVE,
            invited_by_user_id=inv.invited_by_user_id,
            invited_at=inv.created_at,
            joined_at=now,
        )
        session.add(membership)

    inv.status = INVITE_ACCEPTED
    inv.accepted_by_user_id = accepting_user.id
    inv.accepted_at = now
    await session.commit()
    if membership.id is None:
        await session.refresh(membership)
    return membership


# ── Helper: pick the user's "active" workspace ───────────────────────────────
async def resolve_active_workspace(
    session: AsyncSession, user: User, requested_id: Optional[int] = None
) -> tuple[Workspace, WorkspaceMember]:
    """
    Returns (workspace, membership) for the given request.

    Falls back to the user's personal workspace if `requested_id` is missing
    or the user no longer belongs to that workspace.
    """
    if requested_id:
        m = await get_membership(session, workspace_id=requested_id, user_id=user.id)
        if m:
            ws = await get_workspace(session, requested_id)
            if ws:
                return ws, m
    ws = await get_personal_workspace(session, user)
    m = await get_membership(session, workspace_id=ws.id, user_id=user.id)
    return ws, m  # type: ignore[return-value]
