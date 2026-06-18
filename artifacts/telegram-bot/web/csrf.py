"""CSRF protection middleware for the dashboard.

Strategy: double-submit cookie.
- On every response, ensure a `csrf_token` cookie exists (readable by JS,
  NOT HttpOnly — the browser must echo it back in a header).
- For unsafe methods (POST/PATCH/PUT/DELETE), require an `X-CSRF-Token`
  header that matches the cookie.
- Skipped paths: webhook receivers (HMAC-protected), the legacy login
  form (no session yet at submit time), and pure GETs.

Native API clients (Expo / Flutter) opt in by sending both the cookie
they already store and the matching `X-CSRF-Token` header.
"""
from __future__ import annotations

import hmac
import secrets
from typing import Iterable

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

CSRF_COOKIE = "csrf_token"
CSRF_HEADER = "x-csrf-token"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


class CSRFMiddleware(BaseHTTPMiddleware):
    def __init__(
        self,
        app,
        *,
        exempt_paths: Iterable[str] = (),
        cookie_secure: bool = True,
        cookie_samesite: str = "none",
    ):
        super().__init__(app)
        self._exempt = tuple(exempt_paths)
        self._secure = cookie_secure
        self._samesite = cookie_samesite

    def _is_exempt(self, path: str) -> bool:
        return any(path == p or path.startswith(p.rstrip("/") + "/") for p in self._exempt)

    async def dispatch(self, request: Request, call_next):
        method = request.method.upper()
        path = request.url.path

        cookie_token = request.cookies.get(CSRF_COOKIE)

        if method not in SAFE_METHODS and not self._is_exempt(path):
            header_token = request.headers.get(CSRF_HEADER)
            if not cookie_token or not header_token or not hmac.compare_digest(
                cookie_token, header_token
            ):
                return JSONResponse(
                    {"detail": "csrf_token_invalid"}, status_code=403
                )

        response: Response = await call_next(request)

        if not cookie_token:
            new_token = secrets.token_urlsafe(32)
            response.set_cookie(
                CSRF_COOKIE,
                new_token,
                max_age=60 * 60 * 24 * 7,
                httponly=False,    # JS must read it
                secure=self._secure,
                samesite=self._samesite,
            )
        return response
