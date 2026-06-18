"""
AI proofreading service.

Lightly fixes spelling/typos in user-entered free text WITHOUT changing
meaning, tone, or facts. Used as a confirmation step on content creation
(tasks, notes, habits, calendar events) across the bot, mobile and web.

Returns the original alongside the corrected text plus a `changed` flag the
caller can use to decide whether to ask the user "save this?" or just save
the original silently.
"""
from __future__ import annotations

import json
import logging
from typing import Any

from openai import AsyncOpenAI

from config import OPENAI_API_KEY, OPENAI_MODEL

logger = logging.getLogger(__name__)
_client = AsyncOpenAI(api_key=OPENAI_API_KEY)


_SYSTEM_PROMPT = (
    "Ты — корректор текста на русском (или другом языке оригинала). "
    "Твоя единственная задача — исправить орфографические и пунктуационные "
    "ошибки и явные опечатки. "
    "СТРОГИЕ ПРАВИЛА:\n"
    "1. Сохраняй смысл, факты, даты, имена, числа, единицы измерения и тон.\n"
    "2. НЕ перефразируй, НЕ улучшай стиль, НЕ добавляй и НЕ убирай слова, "
    "если это не исправление опечатки.\n"
    "3. Сохраняй регистр (если автор писал строчными — оставь так), "
    "сохраняй эмодзи, ссылки, упоминания @user, хэштеги.\n"
    "4. Если текст уже корректен — верни его без изменений.\n"
    "5. Если поле пустое или это число/код — верни его как есть.\n"
    "Верни строго валидный JSON: {\"corrected\": \"<текст>\"}."
)


async def proofread_text(text: str) -> dict[str, Any]:
    """Return {original, corrected, changed} for a single text string."""
    original = text or ""
    stripped = original.strip()
    # Skip empty / pure-numeric / very short tokens — nothing to fix.
    if not stripped or len(stripped) < 2 or stripped.replace(" ", "").isdigit():
        return {"original": original, "corrected": original, "changed": False}
    try:
        resp = await _client.chat.completions.create(
            model=OPENAI_MODEL,
            messages=[
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": original},
            ],
            response_format={"type": "json_object"},
            temperature=0,
            max_tokens=600,
        )
        raw = resp.choices[0].message.content or "{}"
        data = json.loads(raw)
        corrected = (data.get("corrected") or "").strip()
        if not corrected:
            corrected = original
    except Exception as e:
        logger.warning("Proofread failed, returning original: %s", e)
        corrected = original
    changed = corrected.strip() != original.strip()
    return {"original": original, "corrected": corrected, "changed": changed}


async def proofread_fields(fields: dict[str, str]) -> dict[str, dict[str, Any]]:
    """Proofread several named fields in one batch.

    Returns: {field_name: {original, corrected, changed}}.
    Skips empty values up-front to save tokens.
    """
    out: dict[str, dict[str, Any]] = {}
    for name, value in fields.items():
        if not value or not value.strip():
            out[name] = {"original": value or "", "corrected": value or "", "changed": False}
            continue
        out[name] = await proofread_text(value)
    return out
