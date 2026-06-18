from aiogram import Router
from aiogram.filters import Command
from aiogram.types import Message, CallbackQuery
from database import AsyncSessionLocal
from services import (
    get_or_create_user, get_tasks, get_habits, get_stats,
    get_director_advice, build_day_plan, build_weekly_strategy
)
from utils import back_to_menu_keyboard, format_stats

router = Router()


# ── /director ─────────────────────────────────────────────────────────────────

@router.message(Command("director"))
async def cmd_director(message: Message):
    msg = await message.answer("🧠 AI Директор анализирует твои задачи...")
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, message.from_user)
        tasks = await get_tasks(session, user)
        stats = await get_stats(session, user)
    try:
        advice = await get_director_advice(tasks, stats)
    except Exception as e:
        await msg.edit_text(f"❌ Ошибка AI: {e}")
        return
    text = f"🧠 <b>AI Директор</b>\n\n{advice}"
    await msg.edit_text(text, reply_markup=back_to_menu_keyboard(), parse_mode="HTML")


@router.callback_query(lambda c: c.data == "menu_director")
async def cb_director(callback: CallbackQuery):
    await callback.message.edit_text("🧠 AI Директор анализирует твои задачи...")
    await callback.answer()
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, callback.from_user)
        tasks = await get_tasks(session, user)
        stats = await get_stats(session, user)
    try:
        advice = await get_director_advice(tasks, stats)
    except Exception as e:
        await callback.message.edit_text(f"❌ Ошибка AI: {e}")
        return
    text = f"🧠 <b>AI Директор</b>\n\n{advice}"
    await callback.message.edit_text(text, reply_markup=back_to_menu_keyboard(), parse_mode="HTML")


# ── /plan ─────────────────────────────────────────────────────────────────────

@router.message(Command("plan"))
async def cmd_plan(message: Message):
    msg = await message.answer("📅 AI строит план дня...")
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, message.from_user)
        tasks = await get_tasks(session, user)
    try:
        plan = await build_day_plan(tasks)
    except Exception as e:
        await msg.edit_text(f"❌ Ошибка AI: {e}")
        return
    text = f"📅 <b>План дня</b>\n\n{plan}"
    await msg.edit_text(text, reply_markup=back_to_menu_keyboard(), parse_mode="HTML")


@router.callback_query(lambda c: c.data == "menu_plan")
async def cb_plan(callback: CallbackQuery):
    await callback.message.edit_text("📅 AI строит план дня...")
    await callback.answer()
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, callback.from_user)
        tasks = await get_tasks(session, user)
    try:
        plan = await build_day_plan(tasks)
    except Exception as e:
        await callback.message.edit_text(f"❌ Ошибка AI: {e}")
        return
    text = f"📅 <b>План дня</b>\n\n{plan}"
    await callback.message.edit_text(text, reply_markup=back_to_menu_keyboard(), parse_mode="HTML")


# ── /week ─────────────────────────────────────────────────────────────────────

@router.message(Command("week"))
async def cmd_week(message: Message):
    msg = await message.answer("📆 AI формирует стратегию недели...")
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, message.from_user)
        tasks = await get_tasks(session, user, include_done=False)
        stats = await get_stats(session, user)
    try:
        strategy = await build_weekly_strategy(tasks, stats)
    except Exception as e:
        await msg.edit_text(f"❌ Ошибка AI: {e}")
        return
    text = f"📆 <b>Стратегия недели</b>\n\n{strategy}"
    await msg.edit_text(text, reply_markup=back_to_menu_keyboard(), parse_mode="HTML")


@router.callback_query(lambda c: c.data == "menu_week")
async def cb_week(callback: CallbackQuery):
    await callback.message.edit_text("📆 AI формирует стратегию недели...")
    await callback.answer()
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, callback.from_user)
        tasks = await get_tasks(session, user, include_done=False)
        stats = await get_stats(session, user)
    try:
        strategy = await build_weekly_strategy(tasks, stats)
    except Exception as e:
        await callback.message.edit_text(f"❌ Ошибка AI: {e}")
        return
    text = f"📆 <b>Стратегия недели</b>\n\n{strategy}"
    await callback.message.edit_text(text, reply_markup=back_to_menu_keyboard(), parse_mode="HTML")


# ── /stats ────────────────────────────────────────────────────────────────────

@router.message(Command("stats"))
async def cmd_stats(message: Message):
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, message.from_user)
        stats = await get_stats(session, user)
    text = format_stats(stats)
    await message.answer(text, reply_markup=back_to_menu_keyboard(), parse_mode="HTML")


@router.callback_query(lambda c: c.data == "menu_stats")
async def cb_stats(callback: CallbackQuery):
    async with AsyncSessionLocal() as session:
        user = await get_or_create_user(session, callback.from_user)
        stats = await get_stats(session, user)
    text = format_stats(stats)
    await callback.message.edit_text(text, reply_markup=back_to_menu_keyboard(), parse_mode="HTML")
    await callback.answer()
