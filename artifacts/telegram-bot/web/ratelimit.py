"""Simple in-memory token-bucket rate limiter.

Suitable for single-process FastAPI deployments. For multi-worker setups
this should be backed by Redis — the public API is intentionally narrow
so a future swap is one-file change.
"""
from __future__ import annotations

import time
from collections import defaultdict, deque
from typing import Callable, Optional

from fastapi import HTTPException, Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

# (window_seconds, max_requests) per route prefix
DEFAULT_LIMITS: dict[str, tuple[int, int]] = {
    # path-prefix → (window_sec, max_calls_per_key)
    "/login": (60, 10),
    "/api/whatsapp/send": (60, 30),
    "/api/notes": (60, 60),
    "/api/tasks": (60, 120),
}

_buckets: dict[tuple[str, str], deque[float]] = defaultdict(deque)


def _client_key(request: Request) -> str:
    """Identify the caller. Prefer authenticated session, fall back to IP."""
    try:
        sess = request.session  # may assert if SessionMiddleware missing
    except (AssertionError, AttributeError):
        sess = None
    if sess and sess.get("telegram_id"):
        return f"tg:{sess['telegram_id']}"
    fwd = request.headers.get("x-forwarded-for")
    if fwd:
        return f"ip:{fwd.split(',')[0].strip()}"
    return f"ip:{request.client.host if request.client else 'unknown'}"


def _match_limit(path: str) -> Optional[tuple[str, int, int]]:
    for prefix, (window, limit) in DEFAULT_LIMITS.items():
        if path == prefix or path.startswith(prefix.rstrip("/") + "/"):
            return prefix, window, limit
    return None


class RateLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, key_fn: Callable[[Request], str] = _client_key):
        super().__init__(app)
        self._key_fn = key_fn

    async def dispatch(self, request: Request, call_next):
        if request.method.upper() in ("GET", "HEAD", "OPTIONS"):
            return await call_next(request)
        match = _match_limit(request.url.path)
        if not match:
            return await call_next(request)
        prefix, window, limit = match
        key = (prefix, self._key_fn(request))
        now = time.monotonic()
        bucket = _buckets[key]
        cutoff = now - window
        while bucket and bucket[0] < cutoff:
            bucket.popleft()
        if len(bucket) >= limit:
            return JSONResponse({"detail": "rate_limited"}, status_code=429)
        bucket.append(now)
        return await call_next(request)
