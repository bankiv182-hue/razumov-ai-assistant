"""Centralized OpenAI wrapper: timeout, retry, JSON-safety, max_tokens.

Existing services should migrate to `chat_json` / `chat_text` instead of
calling `client.chat.completions.create` directly. The wrapper is fail-safe:
- bounded timeout (default 30 s)
- exponential backoff with jitter for transient errors
- safe JSON parsing — returns `{}` (or default) on malformed output
- always sets a `max_tokens` ceiling (defends against runaway costs)
"""
from __future__ import annotations

import asyncio
import json
import logging
import random
from typing import Any, Optional

from openai import AsyncOpenAI
from openai import APIConnectionError, APIError, APITimeoutError, RateLimitError

from config import OPENAI_API_KEY, OPENAI_MODEL

logger = logging.getLogger(__name__)

_client = AsyncOpenAI(api_key=OPENAI_API_KEY, timeout=30.0)

DEFAULT_TIMEOUT = 30.0
DEFAULT_MAX_TOKENS = 800
MAX_RETRIES = 3


def get_client() -> AsyncOpenAI:
    return _client


async def _with_retry(coro_factory):
    """Retry transient OpenAI errors with exponential backoff + jitter."""
    last_exc: Optional[Exception] = None
    for attempt in range(MAX_RETRIES):
        try:
            return await coro_factory()
        except (APITimeoutError, APIConnectionError, RateLimitError) as e:
            last_exc = e
            sleep = (2 ** attempt) * 0.5 + random.uniform(0, 0.3)
            logger.warning("LLM transient error (attempt %s/%s): %s; retry in %.1fs",
                           attempt + 1, MAX_RETRIES, e, sleep)
            await asyncio.sleep(sleep)
        except APIError as e:
            # Permanent API error — do not retry.
            logger.error("LLM permanent error: %s", e)
            raise
    assert last_exc is not None
    raise last_exc


async def chat_text(
    *,
    system: str,
    user: str,
    model: Optional[str] = None,
    temperature: float = 0.5,
    max_tokens: int = DEFAULT_MAX_TOKENS,
    timeout: float = DEFAULT_TIMEOUT,
) -> str:
    """Plain-text completion with retry + timeout."""
    async def _call():
        return await asyncio.wait_for(
            _client.chat.completions.create(
                model=model or OPENAI_MODEL,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                temperature=temperature,
                max_tokens=max_tokens,
            ),
            timeout=timeout,
        )
    resp = await _with_retry(_call)
    return (resp.choices[0].message.content or "").strip()


async def chat_json(
    *,
    system: str,
    user: str,
    default: Optional[dict] = None,
    model: Optional[str] = None,
    temperature: float = 0.2,
    max_tokens: int = DEFAULT_MAX_TOKENS,
    timeout: float = DEFAULT_TIMEOUT,
) -> dict:
    """JSON-mode completion. Returns `default` (or `{}`) if parsing fails."""
    async def _call():
        return await asyncio.wait_for(
            _client.chat.completions.create(
                model=model or OPENAI_MODEL,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                response_format={"type": "json_object"},
                temperature=temperature,
                max_tokens=max_tokens,
            ),
            timeout=timeout,
        )
    try:
        resp = await _with_retry(_call)
    except Exception as e:
        logger.warning("chat_json failed: %s", e)
        return dict(default) if default else {}
    try:
        data = json.loads(resp.choices[0].message.content or "{}")
        if not isinstance(data, dict):
            return dict(default) if default else {}
        return data
    except Exception as e:
        logger.warning("chat_json parse failed: %s", e)
        return dict(default) if default else {}
