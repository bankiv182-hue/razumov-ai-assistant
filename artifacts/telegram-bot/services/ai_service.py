"""High-level AI helpers. Thin wrappers around `services.llm` so every
OpenAI call has a bounded timeout, retry, and `max_tokens` ceiling.

Backwards-compatible surface — existing callers (handlers, scheduler,
inbox pipeline) keep their import paths.
"""
from datetime import datetime
from typing import List, Dict, Any, Optional

from services.llm import chat_text, chat_json, get_client
from database.models import Task, Habit

# Re-export the shared async client for embeddings (which `llm.py` doesn't wrap).
client = get_client()


def _format_tasks(tasks: List[Task]) -> str:
    if not tasks:
        return "Нет задач."
    lines = []
    for t in tasks:
        deadline = t.deadline.strftime("%d.%m %H:%M") if t.deadline else "без дедлайна"
        lines.append(
            f"- [{t.priority.upper()}] {t.title} | Категория: {t.category or 'общее'} | Дедлайн: {deadline}"
        )
    return "\n".join(lines)


async def parse_task_from_text(text: str) -> Dict[str, Any]:
    """Parse natural language into structured task fields."""
    today = datetime.now().strftime("%Y-%m-%d %H:%M")
    data = await chat_json(
        system=(
            f"Ты — парсер задач. Сегодня: {today}. "
            "Извлеки из текста поля задачи и верни JSON. "
            "Поля: title (str), description (str|null), category (str|null), "
            "priority (low|medium|high|urgent), deadline (ISO datetime str|null), assignee (str|null). "
            "Верни только валидный JSON без markdown."
        ),
        user=text,
        temperature=0.2,
        max_tokens=400,
        default={"title": text[:100]},
    )
    if data.get("deadline"):
        try:
            dt = datetime.fromisoformat(data["deadline"])
            if dt.tzinfo is not None:
                dt = dt.astimezone(tz=None).replace(tzinfo=None)
            data["deadline"] = dt
        except Exception:
            data["deadline"] = None
    return data


async def get_director_advice(tasks: List[Task], stats: Dict[str, Any]) -> str:
    tasks_text = _format_tasks(tasks[:20])
    return await chat_text(
        system=(
            "Ты — строгий и мудрый AI-директор. Твоя роль — говорить пользователю "
            "ЧТО делать прямо сейчас. Будь конкретным, расставь приоритеты, "
            "объясни причины кратко. Используй структуру: "
            "🎯 Фокус сейчас, ⚡ Срочно, 📋 Далее по плану. "
            "Не более 300 слов. Будь прямым."
        ),
        user=(
            f"Мои задачи:\n{tasks_text}\n\n"
            f"Статистика: выполнено {stats.get('done', 0)}/{stats.get('total', 0)}, "
            f"просрочено {stats.get('overdue', 0)}. "
            "Что мне делать прямо сейчас?"
        ),
        temperature=0.7,
        max_tokens=500,
    )


async def build_day_plan(tasks: List[Task]) -> str:
    tasks_text = _format_tasks(tasks[:30])
    today = datetime.now().strftime("%A, %d %B %Y")
    return await chat_text(
        system=(
            "Ты — AI-планировщик. Составь детальный план дня с 09:00 до 18:00. "
            "Используй формат: ВРЕМЯ — ЗАДАЧА (продолжительность). "
            "Добавь перерывы. Учти приоритеты и дедлайны. "
            "Будь реалистичным — не перегружай план."
        ),
        user=f"Сегодня: {today}\nМои задачи:\n{tasks_text}\n\nСоставь оптимальный план дня.",
        temperature=0.6,
        max_tokens=700,
    )


async def build_weekly_strategy(tasks: List[Task], stats: Dict[str, Any]) -> str:
    tasks_text = _format_tasks(tasks[:40])
    return await chat_text(
        system=(
            "Ты — стратегический AI-консультант. Сформируй стратегию на неделю. "
            "Структура ответа:\n"
            "🏆 1-3 ФОКУСА НЕДЕЛИ\n"
            "📅 РАСПРЕДЕЛЕНИЕ ПО ДНЯМ (Пн-Вс)\n"
            "⚠️ РИСКИ И ПЕРЕГРУЗЫ\n"
            "💡 РЕКОМЕНДАЦИИ\n"
            "Будь конкретным и практичным."
        ),
        user=(
            f"Все мои задачи:\n{tasks_text}\n\n"
            f"Статистика: всего {stats.get('total', 0)}, "
            f"выполнено {stats.get('done', 0)}, просрочено {stats.get('overdue', 0)}. "
            "Сформируй стратегию на неделю."
        ),
        temperature=0.7,
        max_tokens=800,
    )


async def get_smart_notification(
    tasks: List[Task], habits: List[Habit], stats: Dict[str, Any]
) -> Optional[str]:
    tasks_text = _format_tasks([t for t in tasks if not t.is_done][:15])
    habits_text = "\n".join(
        [f"- {h.name} (streak: {h.current_streak})" for h in habits]
    ) or "Нет привычек"
    text = await chat_text(
        system=(
            "Ты — умная система уведомлений. Реши, нужно ли сейчас отправить уведомление пользователю. "
            "Если уведомление нужно — напиши краткое, мотивирующее сообщение (1-3 предложения). "
            "Если уведомление НЕ нужно (нет срочных задач, пользователь и так активен) — ответь 'NO_NOTIFICATION'. "
            "Избегай спама. Учитывай контекст. Используй эмодзи."
        ),
        user=(
            f"Задачи:\n{tasks_text}\n\nПривычки:\n{habits_text}\n\n"
            f"Просрочено: {stats.get('overdue', 0)}, выполнено сегодня: {stats.get('week_done', 0)}. "
            "Нужно ли уведомление?"
        ),
        temperature=0.5,
        max_tokens=200,
    )
    if not text or "NO_NOTIFICATION" in text:
        return None
    return text


# ─── INBOX INTELLIGENCE ─────────────────────────────────────────────────────

async def analyze_email_for_actions(sender: str, subject: str, body: str) -> Dict[str, Any]:
    today = datetime.now().strftime("%Y-%m-%d %H:%M")
    text = (body or "")[:4500]
    return await chat_json(
        system=(
            f"Сегодня: {today}. Ты — ассистент входящих. Анализируешь письма и решаешь, "
            "нужно ли пользователю что-то сделать. Верни ТОЛЬКО JSON с полями: "
            "actionable (bool), confidence (0..1), suggestion_type (task|reminder|followup), "
            "title (короткий заголовок задачи), summary (1-2 предложения о сути письма), "
            "reason (почему это важно), priority (low|medium|high|urgent), "
            "category (Письма|Работа|Финансы|Документы|Встречи|Личное), "
            "deadline (ISO datetime или null), description (детали для задачи). "
            "Если письмо рекламное/информационное/не требует действий — actionable=false."
        ),
        user=f"От: {sender}\nТема: {subject}\n\nТело:\n{text}",
        temperature=0.3,
        max_tokens=400,
        default={"actionable": False},
    )


async def analyze_event_for_prep(
    title: str, description: str, starts_at: str, participants: List[str]
) -> Dict[str, Any]:
    today = datetime.now().strftime("%Y-%m-%d %H:%M")
    return await chat_json(
        system=(
            f"Сегодня: {today}. Ты — ассистент календаря. По встрече решаешь, нужна ли подготовка. "
            "Верни ТОЛЬКО JSON: actionable (bool), confidence (0..1), suggestion_type ('prep_task'), "
            "title (что подготовить), summary (1-2 предложения), reason (почему), "
            "priority (low|medium|high|urgent), category ('Встречи'), "
            "deadline (ISO — за 1-2 часа до встречи или null), description. "
            "Если встреча рутинная — actionable=false."
        ),
        user=(
            f"Название: {title}\nНачало: {starts_at}\n"
            f"Участники: {', '.join(participants[:10]) if participants else '—'}\n\n"
            f"Описание:\n{(description or '')[:2000]}"
        ),
        temperature=0.3,
        max_tokens=350,
        default={"actionable": False},
    )


async def summarize_email(subject: str, body: str) -> str:
    return await chat_text(
        system="Резюмируй письмо одним коротким предложением на русском.",
        user=f"Тема: {subject}\n\n{(body or '')[:2000]}",
        temperature=0.3,
        max_tokens=120,
    )


async def structure_note(raw_text: str) -> Dict[str, Any]:
    data = await chat_json(
        system=(
            "Ты — ассистент по заметкам. Преобразуй заметку пользователя в структурированный JSON. "
            "Поля: summary (1 предложение, суть), key_points (список ключевых мыслей до 6 шт), "
            "action_items (конкретные дела, которые надо сделать; пустой список если нет), "
            "tags (короткие теги-метки до 6 шт, без #), important (bool, true если есть срочные/важные действия). "
            "Отвечай только валидным JSON на русском."
        ),
        user=raw_text[:6000],
        temperature=0.3,
        max_tokens=600,
        default={"summary": raw_text[:300], "key_points": [], "action_items": [], "tags": [], "important": False},
    )
    data.setdefault("summary", "")
    for k in ("key_points", "action_items", "tags"):
        v = data.get(k) or []
        if not isinstance(v, list):
            v = [str(v)]
        data[k] = [str(x) for x in v]
    data["important"] = bool(data.get("important"))
    return data


async def parse_note(raw_text: str) -> Dict[str, Any]:
    return await structure_note(raw_text)


async def embed_text(text: str) -> List[float]:
    text = (text or "").strip()[:8000]
    if not text:
        return []
    resp = await client.embeddings.create(model="text-embedding-3-small", input=text)
    return list(resp.data[0].embedding)


async def semantic_rank_notes(query: str, candidates: List[Dict[str, Any]], limit: int = 10) -> List[int]:
    if not candidates:
        return []
    text = "\n".join(f"#{c['id']}: {c['summary'][:200]}" for c in candidates[:30])
    data = await chat_json(
        system=(
            "Ты — поисковая система по личным заметкам. По запросу пользователя выбери "
            "самые релевантные заметки из списка и верни ТОЛЬКО JSON: "
            '{"ids": [int, int, ...]} в порядке убывания релевантности. '
            "Не добавляй заметки, которые точно не релевантны."
        ),
        user=f"Запрос: {query}\n\nЗаметки:\n{text}\n\nВерни до {limit} ID.",
        temperature=0.0,
        max_tokens=200,
        default={"ids": []},
    )
    try:
        return [int(x) for x in (data.get("ids") or [])][:limit]
    except Exception:
        return []


async def rank_message_importance(sender: str, subject: str, snippet: str) -> float:
    text = await chat_text(
        system="Оцени важность письма от 0 до 1. Верни ТОЛЬКО число.",
        user=f"От: {sender}\nТема: {subject}\n{snippet[:500]}",
        temperature=0.0,
        max_tokens=8,
    )
    try:
        return max(0.0, min(1.0, float(text.strip())))
    except Exception:
        return 0.3
