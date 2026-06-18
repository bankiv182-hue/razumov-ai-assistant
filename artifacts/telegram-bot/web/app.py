"""
FastAPI web dashboard for the existing Telegram AI assistant.
Reuses all existing services and the same SQLite database.
"""
import sys
import os
import logging

# Make sibling imports work when running `uvicorn web.app:app`
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler as default_http_exception_handler
from fastapi.staticfiles import StaticFiles
from fastapi.responses import RedirectResponse
from starlette.middleware.sessions import SessionMiddleware
from starlette.exceptions import HTTPException as StarletteHTTPException
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from config import SESSION_SECRET
from database import init_db
from web.api import router as api_router
from web.pages import router as pages_router
from web.csrf import CSRFMiddleware
from web.ratelimit import RateLimitMiddleware
from services.reminder_service import init_reminder_service

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Lightweight scheduler so reminder_service.schedule_task_reminder works from web
_web_scheduler = AsyncIOScheduler()


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    if not _web_scheduler.running:
        _web_scheduler.start()
    # Reminder service in web doesn't have a Bot instance to send pushes itself —
    # but the bot's own scheduler handles real-time deadlines. Web's reminder
    # service init keeps API parity (no-op when bot isn't reachable).
    init_reminder_service(_web_scheduler, None)
    logger.info("Web dashboard started.")
    yield
    if _web_scheduler.running:
        _web_scheduler.shutdown()


app = FastAPI(title="AI Assistant Dashboard", lifespan=lifespan)


class StripPathPrefixMiddleware:
    """Strip a fixed URL prefix (e.g. ``/dashboard``) from incoming ASGI paths.

    In Replit dev the workspace proxy already strips the ``/dashboard`` artifact
    prefix before forwarding requests, so the app sees clean paths like
    ``/login``. In deployment, the Google Frontend forwards the full path
    (``/dashboard/login``) and our routes — defined without the prefix — would
    otherwise return 404. This middleware makes both environments behave
    identically: if the path begins with the prefix, strip it and record the
    original prefix as ``root_path`` (so url generation still works).
    """

    def __init__(self, app, prefix: str):
        self.app = app
        self.prefix = prefix.rstrip("/")

    async def __call__(self, scope, receive, send):
        if scope.get("type") in ("http", "websocket") and self.prefix:
            path = scope.get("path", "")
            if path == self.prefix or path.startswith(self.prefix + "/"):
                new_scope = dict(scope)
                new_scope["path"] = path[len(self.prefix):] or "/"
                raw = scope.get("raw_path")
                if raw:
                    prefix_b = self.prefix.encode("latin-1")
                    if raw == prefix_b or raw.startswith(prefix_b + b"/"):
                        new_scope["raw_path"] = raw[len(prefix_b):] or b"/"
                new_scope["root_path"] = self.prefix
                scope = new_scope
        await self.app(scope, receive, send)


# Middleware order matters. add_middleware wraps last-added as outermost,
# so the request travels outermost→innermost. We need:
#
#   StripPath (outermost)  → normalizes /dashboard prefix BEFORE CSRF/RateLimit
#                            evaluate request.url.path
#   SessionMiddleware      → parses session cookie (CSRF needs request.session)
#   CSRFMiddleware         → reads session, enforces double-submit token
#   RateLimitMiddleware    → reads session for per-user keying
#   app                    → routes
#
# Therefore we add them in reverse: RateLimit → CSRF → Session → StripPath.
app.add_middleware(RateLimitMiddleware)

app.add_middleware(
    CSRFMiddleware,
    exempt_paths=(
        "/api/whatsapp/webhook",
        "/login",
        "/healthz",
    ),
    cookie_secure=True,
    cookie_samesite="none",
)

app.add_middleware(
    SessionMiddleware,
    secret_key=SESSION_SECRET,
    same_site="none",   # required so cookies work inside the Replit preview iframe
    https_only=True,    # required when same_site="none"
    max_age=60 * 60 * 24 * 14,
)

# Outermost: must run before CSRF/RateLimit so they see the stripped path.
app.add_middleware(StripPathPrefixMiddleware, prefix="/dashboard")

app.include_router(api_router)
app.include_router(pages_router)


@app.get("/healthz")
async def healthz():
    return {"ok": True}

static_dir = os.path.join(os.path.dirname(__file__), "static")
if os.path.isdir(static_dir):
    app.mount("/static", StaticFiles(directory=static_dir), name="static")


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    # 303 redirects (used in require_user dependency) become real redirect responses
    if exc.status_code == 303 and exc.headers and exc.headers.get("Location"):
        return RedirectResponse(exc.headers["Location"], status_code=303)
    # Defer to FastAPI's default for everything else (404, 400, 401, etc.)
    return await default_http_exception_handler(request, exc)
