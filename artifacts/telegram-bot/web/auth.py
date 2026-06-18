"""
Auth / context helpers for the FastAPI dashboard.

Adds workspace + membership resolution on top of the original cookie-session
login so existing routes keep working unchanged while new routes can require
specific roles.
"""
from typing import Optional

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select

from database import AsyncSessionLocal
from database.models import User, Workspace, WorkspaceMember
from services.workspace_service import resolve_active_workspace
from services.permissions import can


SESSION_KEY_TELEGRAM_ID = "telegram_id"
SESSION_KEY_WORKSPACE_ID = "workspace_id"


async def get_user_from_session(request: Request) -> Optional[User]:
    telegram_id = request.session.get(SESSION_KEY_TELEGRAM_ID)
    if not telegram_id:
        return None
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            select(User).where(User.telegram_id == telegram_id)
        )
        return result.scalar_one_or_none()


async def require_user(request: Request) -> User:
    user = await get_user_from_session(request)
    if not user:
        # API clients (mobile app, fetch) want JSON 401, not an HTML redirect.
        # Detect by path or Accept header.
        path = request.url.path or ""
        accept = (request.headers.get("accept") or "").lower()
        wants_json = (
            "/api/" in path
            or path.endswith("/api")
            or "application/json" in accept
        )
        if wants_json:
            raise HTTPException(status_code=401, detail="unauthorized")
        bp = request.scope.get("root_path", "") or ""
        raise HTTPException(
            status_code=status.HTTP_303_SEE_OTHER,
            headers={"Location": f"{bp}/login"},
        )
    return user


class AuthContext:
    """Bundle of (user, workspace, membership) for permission-aware routes."""

    def __init__(self, user: User, workspace: Workspace, membership: WorkspaceMember):
        self.user = user
        self.workspace = workspace
        self.membership = membership

    @property
    def role(self) -> str:
        return self.membership.role

    def can(self, action: str) -> bool:
        return can(action, self.membership.role)


async def require_context(
    request: Request, user: User = Depends(require_user)
) -> AuthContext:
    """Resolve the user's active workspace + membership."""
    requested = request.session.get(SESSION_KEY_WORKSPACE_ID)
    async with AsyncSessionLocal() as session:
        ws, membership = await resolve_active_workspace(session, user, requested)
    if membership is None:
        # extremely unlikely after migration but be defensive
        raise HTTPException(status_code=403, detail="no_workspace_membership")
    return AuthContext(user=user, workspace=ws, membership=membership)


def require_permission(action: str):
    """Dependency factory: 403 unless the active member has `action` permission."""

    async def _dep(ctx: AuthContext = Depends(require_context)) -> AuthContext:
        if not ctx.can(action):
            raise HTTPException(status_code=403, detail=f"forbidden:{action}")
        return ctx

    return _dep
