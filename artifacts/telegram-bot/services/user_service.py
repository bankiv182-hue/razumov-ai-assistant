from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from database.models import User
from aiogram.types import User as TgUser


async def get_or_create_user(session: AsyncSession, tg_user: TgUser) -> User:
    result = await session.execute(
        select(User).where(User.telegram_id == tg_user.id)
    )
    user = result.scalar_one_or_none()
    if not user:
        user = User(
            telegram_id=tg_user.id,
            username=tg_user.username,
            first_name=tg_user.first_name,
        )
        session.add(user)
        await session.commit()
        await session.refresh(user)

    # Ensure the user has a personal workspace + Owner membership.
    # This is idempotent and safe for both new users and legacy users
    # whose workspaces were created by the startup migration.
    try:
        from services.workspace_service import get_personal_workspace
        await get_personal_workspace(session, user)
    except Exception:
        # Never block bot login on workspace setup failure; the migration
        # path will reconcile on the next startup.
        pass
    return user
