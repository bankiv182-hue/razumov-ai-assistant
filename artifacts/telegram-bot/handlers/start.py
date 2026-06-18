import hashlib
import secrets
from datetime import datetime, timedelta

from aiogram import Router
from aiogram.filters import CommandStart, Command
from aiogram.types import (
    Message, CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup,
)
from database import AsyncSessionLocal
from database.models import LoginToken
from services import get_or_create_user
from utils import main_menu_keyboard
from utils.html import h

router = Router()

DASHBOARD_URL = "https://a-razumov-assist.replit.app/dashboard/login"


def _dashboard_url_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🌐 Открыть дашборд", url=DASHBOARD_URL)],
        [InlineKeyboardButton(text="🏠 Меню", callback_data="main_menu")],
    ])

WELCOME_TEXT = (
    "👋 Привет, <b>{name}</b>!\n\n"
    "Я твой персональный AI-ассистент — <b>CEO-менеджер</b> твоей жизни.\n\n"
    "Я помогу тебе:\n"
    "📋 Управлять задачами с AI-приоритизацией\n"
    "🔄 Отслеживать привычки и стрики\n"
    "🧠 Получать AI-директивы: что делать прямо сейчас\n"
    "📅 Строить план дня и стратегию недели\n"
    "📊 Анализировать продуктивность\n"
    "🔔 Получать умные уведомления\n\n"
    "🌐 <b>Web-дашборд</b>: команда /web выдаст одноразовый код для входа.\n"
    "Ваш Telegram ID: <code>{tid}</code>\n\n"
    "Выбери действие:"
)


@router.message(CommandStart())
async def cmd_start(message: Message):
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, message.from_user)
    text = WELCOME_TEXT.format(name=h(message.from_user.first_name or "друг"), tid=message.from_user.id)
    await message.answer(text, reply_markup=main_menu_keyboard(), parse_mode="HTML")


@router.callback_query(lambda c: c.data == "main_menu")
async def cb_main_menu(callback: CallbackQuery):
    text = "🏠 <b>Главное меню</b>\n\nВыбери действие:"
    await callback.message.edit_text(text, reply_markup=main_menu_keyboard(), parse_mode="HTML")
    await callback.answer()


@router.message(Command("web"))
async def cmd_web(message: Message):
    """Issue a one-time login code for the web dashboard (valid 10 minutes)."""
    code = f"{secrets.randbelow(1_000_000):06d}"
    code_hash = hashlib.sha256(code.encode("utf-8")).hexdigest()
    expires_at = datetime.utcnow() + timedelta(minutes=10)
    async with AsyncSessionLocal() as session:
        await get_or_create_user(session, message.from_user)
        token = LoginToken(
            telegram_id=message.from_user.id,
            code=None,                # do NOT persist plaintext anymore
            code_hash=code_hash,
            attempts=0,
            expires_at=expires_at,
        )
        session.add(token)
        await session.commit()

    text = (
        "🔐 <b>Код входа в web-дашборд</b>\n\n"
        f"Ваш Telegram ID: <code>{message.from_user.id}</code>\n"
        f"Одноразовый код: <code>{code}</code>\n\n"
        "⏱ Код действителен 10 минут. Нажмите кнопку ниже, "
        "введите Telegram ID и код.\n"
        "❗️ Никому не передавайте этот код."
    )
    await message.answer(text, parse_mode="HTML", reply_markup=_dashboard_url_kb())
