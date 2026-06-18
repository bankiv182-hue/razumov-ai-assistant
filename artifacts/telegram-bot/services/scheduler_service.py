import logging
from datetime import datetime, timedelta
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from aiogram import Bot
from sqlalchemy import select
from database import AsyncSessionLocal
from database.models import (
    User, AISuggestion, ExternalMessage, Task,
    SUGG_NEEDS_CONFIRM, SUGG_CREATED, RULE_IMPORTANT,
    TRIAGE_IMPORTANT_TASK,
)
from utils.html import h
from services.task_service import get_tasks, postpone_overdue_tasks
from services.habit_service import get_habits
from services.analytics_service import get_stats
from services.ai_service import get_smart_notification
from services.sender_rules_service import lookup as lookup_rule

logger = logging.getLogger(__name__)


async def send_smart_notifications(bot: Bot):
    async with AsyncSessionLocal() as session:
        result = await session.execute(select(User))
        users = result.scalars().all()

    for user in users:
        try:
            async with AsyncSessionLocal() as session:
                from database.models import User as UserModel
                db_user_result = await session.execute(
                    select(UserModel).where(UserModel.id == user.id)
                )
                db_user = db_user_result.scalar_one_or_none()
                if not db_user:
                    continue
                tasks = await get_tasks(session, db_user)
                habits = await get_habits(session, db_user)
                stats = await get_stats(session, db_user)

            notification = await get_smart_notification(tasks, habits, stats)
            if notification:
                await bot.send_message(user.telegram_id, notification, parse_mode="HTML")
        except Exception as e:
            logger.warning(f"Failed to notify user {user.telegram_id}: {e}")


async def auto_postpone_overdue(bot: Bot):
    async with AsyncSessionLocal() as session:
        count = await postpone_overdue_tasks(session)
    if count > 0:
        logger.info(f"Auto-postponed {count} overdue tasks")


async def sync_inbox_sources(bot: Bot):
    """Pull new emails / events from all connected accounts and run AI analysis."""
    try:
        from services.integrations import sync_all_users
        n = await sync_all_users()
        if n:
            logger.info(f"Inbox sync: processed {n} new items")
    except Exception as e:
        logger.warning(f"Inbox sync failed: {e}")


async def notify_inbox_suggestions(bot: Bot):
    """Send batched inbox alerts.

    - Auto-created tasks from email triage (status=SUGG_CREATED, not yet
      notified) → "📧 Важное письмо → создана задача" nudge per item.
    - Important senders → per-item immediate.
    - Normal needs-confirmation items → single digest.
    All user/AI strings are HTML-escaped before being sent to Telegram.
    """
    async with AsyncSessionLocal() as session:
        res = await session.execute(select(User))
        users = res.scalars().all()
        for user in users:
            # 1) Auto-created tasks awaiting first notification
            auto_res = await session.execute(
                select(AISuggestion).where(
                    AISuggestion.user_id == user.id,
                    AISuggestion.status == SUGG_CREATED,
                    AISuggestion.notified_at.is_(None),
                ).order_by(AISuggestion.created_at.desc()).limit(20)
            )
            auto_created = auto_res.scalars().all()

            # 2) Items waiting for confirmation
            sugg_res = await session.execute(
                select(AISuggestion).where(
                    AISuggestion.user_id == user.id,
                    AISuggestion.status == SUGG_NEEDS_CONFIRM,
                    AISuggestion.notified_at.is_(None),
                ).order_by(AISuggestion.created_at.desc()).limit(20)
            )
            pending = sugg_res.scalars().all()

            if not auto_created and not pending:
                continue

            try:
                # Auto-created tasks from email triage
                for s in auto_created:
                    em = None
                    if s.external_message_id:
                        em_res = await session.execute(
                            select(ExternalMessage).where(ExternalMessage.id == s.external_message_id)
                        )
                        em = em_res.scalar_one_or_none()
                    deadline_str = "—"
                    attachments_str = ""
                    if s.created_task_id:
                        t_res = await session.execute(select(Task).where(Task.id == s.created_task_id))
                        task = t_res.scalar_one_or_none()
                        if task and task.deadline:
                            deadline_str = task.deadline.strftime("%Y-%m-%d %H:%M")
                    if em and em.raw_metadata_json:
                        try:
                            import json as _json
                            atts = (_json.loads(em.raw_metadata_json) or {}).get("attachments") or []
                            if atts:
                                attachments_str = ", ".join(a.get("filename", "?") for a in atts[:5])
                        except Exception:
                            pass
                    await bot.send_message(
                        user.telegram_id,
                        (
                            "📧 <b>Важное письмо → создана задача</b>\n\n"
                            f"От: <code>{h(s.sender_email or '—')}</code>\n"
                            f"Тема: {h((em.subject_or_title if em else s.title) or '—')}\n"
                            f"Почему важно: <i>{h(s.ai_reason or '—')}</i>\n"
                            f"Задача: <b>{h(s.title)}</b>\n"
                            f"Дедлайн: {h(deadline_str)}\n"
                            + (f"Вложения: {h(attachments_str)}\n" if attachments_str else "")
                        ),
                        parse_mode="HTML",
                    )
                    s.notified_at = datetime.utcnow()

                # Important senders that need confirmation
                important = []
                normal = []
                for s in pending:
                    rule = await lookup_rule(session, user, s.sender_email or "")
                    (important if rule == RULE_IMPORTANT else normal).append(s)

                for s in important:
                    await bot.send_message(
                        user.telegram_id,
                        (
                            "⭐ <b>Важный отправитель</b>\n"
                            f"От: <code>{h(s.sender_email or '—')}</code>\n"
                            f"<b>{h(s.title)}</b>\n"
                            f"{h((s.summary or '')[:200])}\n\n"
                            "Откройте /review для подтверждения."
                        ),
                        parse_mode="HTML",
                    )
                    s.notified_at = datetime.utcnow()

                if normal:
                    lines = [f"📥 <b>Входящие требуют решения ({len(normal)})</b>"]
                    for s in normal[:5]:
                        lines.append(f"• [{h(s.source_badge or '—')}] {h(s.title)}")
                    lines.append("\nОткройте /review для подтверждения.")
                    await bot.send_message(user.telegram_id, "\n".join(lines), parse_mode="HTML")
                    for s in normal:
                        s.notified_at = datetime.utcnow()
                await session.commit()
            except Exception as e:
                logger.warning(f"notify_inbox failed user={user.telegram_id}: {type(e).__name__}")


def setup_scheduler(bot: Bot) -> AsyncIOScheduler:
    scheduler = AsyncIOScheduler()
    scheduler.add_job(send_smart_notifications, "interval", minutes=30, args=[bot], id="smart_notifications", replace_existing=True)
    scheduler.add_job(auto_postpone_overdue, "interval", hours=1, args=[bot], id="auto_postpone", replace_existing=True)
    scheduler.add_job(sync_inbox_sources, "interval", minutes=10, args=[bot], id="sync_inbox", replace_existing=True)
    scheduler.add_job(notify_inbox_suggestions, "interval", minutes=60, args=[bot], id="notify_inbox", replace_existing=True)
    return scheduler
