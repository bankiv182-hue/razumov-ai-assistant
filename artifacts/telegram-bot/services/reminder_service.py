import logging
from datetime import datetime, timedelta
from typing import Optional
from aiogram import Bot
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from database import AsyncSessionLocal
from database.models import Task, User
from sqlalchemy import select
from utils.html import h

logger = logging.getLogger(__name__)

DEFAULT_REMINDER_MINUTES = 10

_scheduler: Optional[AsyncIOScheduler] = None
_bot: Optional[Bot] = None


def init_reminder_service(scheduler: AsyncIOScheduler, bot: Bot):
    global _scheduler, _bot
    _scheduler = scheduler
    _bot = bot


async def _send_reminder(task_id: int, telegram_id: int):
    """Sends a push notification for an upcoming task."""
    if _bot is None:
        return
    async with AsyncSessionLocal() as session:
        result = await session.execute(select(Task).where(Task.id == task_id))
        task = result.scalar_one_or_none()
        if not task or task.is_done:
            return
        # Idempotency guard — APScheduler may re-arm a job after a restart
        # if persisted-jobs are added later; reminder_sent_at protects us.
        if task.reminder_sent_at is not None:
            return
        deadline_str = task.deadline.strftime("%H:%M") if task.deadline else "скоро"
        from utils.formatters import PRIORITY_EMOJI
        emoji = PRIORITY_EMOJI.get(task.priority, "🟡")
        text = (
            f"🔔 <b>Напоминание!</b>\n\n"
            f"{emoji} <b>{h(task.title)}</b>\n"
            f"⏰ Дедлайн в {h(deadline_str)} (через 10 минут)\n"
        )
        if task.category:
            text += f"📂 {h(task.category)}\n"
        if task.description:
            text += f"\n📝 <i>{h(task.description)}</i>"
        try:
            await _bot.send_message(telegram_id, text, parse_mode="HTML")
            task.reminder_sent_at = datetime.utcnow()
            await session.commit()
            logger.info(f"Sent reminder for task {task_id} to user {telegram_id}")
        except Exception as e:
            logger.warning(f"Failed to send reminder for task {task_id}: {e}")


def schedule_task_reminder(
    task: Task,
    telegram_id: int,
    minutes_before: int = DEFAULT_REMINDER_MINUTES,
):
    """Schedule a one-shot reminder fire-time = deadline - minutes_before."""
    if _scheduler is None or task.deadline is None:
        return
    fire_at = task.deadline - timedelta(minutes=minutes_before)
    if fire_at <= datetime.utcnow():
        # Deadline already too close or in past — fire immediately if still future deadline
        if task.deadline > datetime.utcnow():
            fire_at = datetime.utcnow() + timedelta(seconds=5)
        else:
            return
    job_id = f"reminder_task_{task.id}"
    try:
        _scheduler.add_job(
            _send_reminder,
            trigger="date",
            run_date=fire_at,
            args=[task.id, telegram_id],
            id=job_id,
            replace_existing=True,
        )
        logger.info(f"Scheduled reminder for task {task.id} at {fire_at.isoformat()}")
    except Exception as e:
        logger.warning(f"Failed to schedule reminder for task {task.id}: {e}")


async def notify_user_text(telegram_id: int, text: str) -> bool:
    """Best-effort push notification helper used by external connectors
    (e.g. WhatsApp important-sender alerts). Silently no-ops if the bot
    is not yet initialized (web dashboard process)."""
    if _bot is None:
        return False
    try:
        await _bot.send_message(telegram_id, text, parse_mode="HTML")
        return True
    except Exception as e:
        logger.warning("notify_user_text failed for %s: %s", telegram_id, e)
        return False


def cancel_task_reminder(task_id: int):
    if _scheduler is None:
        return
    job_id = f"reminder_task_{task_id}"
    try:
        _scheduler.remove_job(job_id)
    except Exception:
        pass
