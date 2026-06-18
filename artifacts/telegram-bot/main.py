import asyncio
import logging
import sys
import os

# Ensure the bot directory is in path
sys.path.insert(0, os.path.dirname(__file__))

from aiogram import Bot, Dispatcher
from aiogram.enums import ParseMode
from aiogram.client.default import DefaultBotProperties
from aiogram.fsm.storage.memory import MemoryStorage

from config import TELEGRAM_BOT_TOKEN
from database import init_db
from handlers import (
    start_router, tasks_router, habits_router, ai_router,
    inbox_router, senders_router, notes_router, workspace_router,
    menu_router, fallback_router, proofread_router, whatsapp_router,
    ops_router, telegram_capture_router, dossier_router,
)
from services.scheduler_service import setup_scheduler
from services.reminder_service import init_reminder_service

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    stream=sys.stdout,
)
logger = logging.getLogger(__name__)


async def main():
    logger.info("Starting Telegram AI Assistant Bot...")

    # Initialize database
    await init_db()
    logger.info("Database initialized.")

    # Create bot and dispatcher
    bot = Bot(
        token=TELEGRAM_BOT_TOKEN,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher(storage=MemoryStorage())

    # Register routers (order matters)
    dp.include_router(start_router)
    # Proofread Yes/No callback handler must be registered BEFORE the routers
    # whose FSM states it returns control to (tasks/notes/habits).
    dp.include_router(proofread_router)
    dp.include_router(habits_router)
    dp.include_router(ai_router)
    dp.include_router(inbox_router)
    dp.include_router(senders_router)
    dp.include_router(whatsapp_router)
    dp.include_router(notes_router)
    dp.include_router(workspace_router)
    dp.include_router(ops_router)
    dp.include_router(telegram_capture_router)
    dp.include_router(dossier_router)
    dp.include_router(menu_router)
    dp.include_router(tasks_router)
    dp.include_router(fallback_router)

    # Setup and start scheduler
    scheduler = setup_scheduler(bot)
    scheduler.start()
    init_reminder_service(scheduler, bot)
    logger.info("Scheduler started.")

    # Set bot commands
    from aiogram.types import BotCommand
    await bot.set_my_commands([
        BotCommand(command="start", description="Запустить бота"),
        BotCommand(command="menu", description="🏠 Меню всех команд (кнопки)"),
        BotCommand(command="add", description="Добавить задачу (AI парсинг)"),
        BotCommand(command="list", description="Список задач"),
        BotCommand(command="plan", description="AI план дня"),
        BotCommand(command="director", description="AI директор — что делать сейчас"),
        BotCommand(command="stats", description="Аналитика продуктивности"),
        BotCommand(command="habit", description="Добавить привычку"),
        BotCommand(command="done_habit", description="Выполнить привычку"),
        BotCommand(command="week", description="AI стратегия недели"),
        BotCommand(command="brief", description="🌅 Утренний brief"),
        BotCommand(command="actions", description="🤖 Действия ИИ на подтверждение"),
        BotCommand(command="projects", description="📁 Активные проекты"),
        BotCommand(command="inbox", description="📥 AI входящие"),
        BotCommand(command="review", description="📋 Подтвердить предложения AI"),
        BotCommand(command="important_senders", description="⭐ Важные отправители"),
        BotCommand(command="ignored_senders", description="🚫 Игнорируемые"),
        BotCommand(command="sender_rules", description="📋 Все правила отправителей"),
        BotCommand(command="mark_important", description="⭐ Отметить важного: /mark_important email"),
        BotCommand(command="mark_ignore", description="🚫 Игнор: /mark_ignore email"),
        BotCommand(command="unmark_sender", description="🗑 Удалить правило: /unmark_sender email"),
        BotCommand(command="note", description="📝 Добавить заметку"),
        BotCommand(command="notes", description="📚 Мои заметки"),
        BotCommand(command="find_note", description="🔍 Поиск по заметкам"),
        BotCommand(command="workspace", description="👥 Рабочие пространства и роли"),
        BotCommand(command="accept_invite", description="🎟 Принять приглашение: /accept_invite токен"),
        BotCommand(command="whatsapp_inbox", description="💬 WhatsApp Inbox"),
        BotCommand(command="whatsapp_review", description="📋 WhatsApp: подтвердить AI-предложения"),
        BotCommand(command="whatsapp_rules", description="📋 WhatsApp: правила контактов"),
        BotCommand(command="mark_whatsapp_important", description="⭐ WhatsApp важный: /mark_whatsapp_important 7999..."),
        BotCommand(command="mark_whatsapp_ignore", description="🚫 WhatsApp игнор: /mark_whatsapp_ignore 7999..."),
        BotCommand(command="tg_capture_on", description="📡 Включить сбор Telegram-сообщений"),
        BotCommand(command="tg_capture_off", description="🔕 Выключить сбор Telegram-сообщений"),
        BotCommand(command="tg_capture_status", description="ℹ️ Статус сбора Telegram"),
        BotCommand(command="tg_inbox", description="📥 Telegram-входящие"),
        BotCommand(command="tg_review", description="📋 Telegram: на разбор"),
        BotCommand(command="dossier", description="📇 Досье: /dossier ИмяФамилия"),
        BotCommand(command="dossiers", description="📇 Все мои досье"),
    ])

    logger.info("Bot is running. Press Ctrl+C to stop.")
    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        scheduler.shutdown()
        await bot.session.close()
        logger.info("Bot stopped.")


if __name__ == "__main__":
    asyncio.run(main())
