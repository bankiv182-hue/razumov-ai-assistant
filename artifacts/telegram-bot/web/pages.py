import hashlib
import logging
from datetime import datetime
from fastapi import APIRouter, Request, Form, Depends
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
import os

from database import AsyncSessionLocal
from database.models import User, LoginToken
from web.auth import get_user_from_session, require_user
from services.audit import log_event

templates = Jinja2Templates(directory=os.path.join(os.path.dirname(__file__), "templates"))
router = APIRouter()
logger = logging.getLogger(__name__)

MAX_LOGIN_ATTEMPTS = 5


def _bp(request: Request) -> str:
    return request.scope.get("root_path", "") or ""


def _client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


@router.get("/", response_class=HTMLResponse)
async def root(request: Request):
    user = await get_user_from_session(request)
    bp = _bp(request)
    if not user:
        return RedirectResponse(f"{bp}/login", status_code=303)
    return templates.TemplateResponse("dashboard.html", _ctx(request, user))


@router.get("/login", response_class=HTMLResponse)
async def login_page(request: Request, error: str = None):
    return templates.TemplateResponse(
        "login.html",
        {"request": request, "error": error, "user": None, "bp": _bp(request)},
    )


@router.post("/login")
async def login_submit(
    request: Request,
    telegram_id: str = Form(...),
    code: str = Form(...),
):
    bp = _bp(request)
    ip = _client_ip(request)
    try:
        tid = int(telegram_id.strip())
    except ValueError:
        return RedirectResponse(
            f"{bp}/login?error=Telegram+ID+должен+быть+числом", status_code=303
        )
    code = code.strip()
    code_hash = hashlib.sha256(code.encode("utf-8")).hexdigest() if code else ""

    # Generic error message — never reveal whether the user exists.
    BAD = (f"{bp}/login?error=Неверный+или+просроченный+код.+"
           f"Запросите+новый+командой+/web+в+боте")

    async with AsyncSessionLocal() as session:
        result = await session.execute(select(User).where(User.telegram_id == tid))
        user = result.scalar_one_or_none()
        if not user:
            log_event("login.failed", outcome="user_not_found",
                      metadata={"telegram_id": tid}, request_ip=ip)
            return RedirectResponse(BAD, status_code=303)

        # Match by hash first (current path), fall back to legacy plaintext
        # for any tokens issued in the brief deploy window before this change.
        token_res = await session.execute(
            select(LoginToken).where(
                LoginToken.telegram_id == tid,
                LoginToken.used == False,
                LoginToken.expires_at > datetime.utcnow(),
            ).order_by(LoginToken.id.desc())
        )
        candidates = token_res.scalars().all()
        token = None
        for t in candidates:
            if (t.attempts or 0) >= MAX_LOGIN_ATTEMPTS:
                continue
            if t.code_hash and t.code_hash == code_hash:
                token = t
                break
            if t.code and t.code == code:   # legacy fallback
                token = t
                break

        if not token:
            # Increment attempts on the most recent live token to throttle brute force.
            if candidates:
                latest = candidates[0]
                latest.attempts = (latest.attempts or 0) + 1
                await session.commit()
            log_event("login.failed", user_id=user.id, outcome="bad_code",
                      metadata={"telegram_id": tid}, request_ip=ip)
            return RedirectResponse(BAD, status_code=303)

        token.used = True
        token.used_at = datetime.utcnow()
        await session.commit()

    request.session["telegram_id"] = tid
    log_event("login.success", user_id=user.id,
              metadata={"telegram_id": tid}, request_ip=ip)
    return RedirectResponse(f"{bp}/", status_code=303)


@router.get("/logout")
async def logout(request: Request):
    tid = request.session.get("telegram_id")
    request.session.clear()
    if tid:
        log_event("logout", metadata={"telegram_id": tid},
                  request_ip=_client_ip(request))
    return RedirectResponse(f"{_bp(request)}/login", status_code=303)


def _ctx(request: Request, user: User, **extra):
    return {"request": request, "user": user, "bp": _bp(request), **extra}


@router.get("/dashboard", response_class=HTMLResponse, include_in_schema=False)
async def dashboard_legacy(request: Request):
    return RedirectResponse(f"{_bp(request) or ''}/", status_code=303)


@router.get("/tasks", response_class=HTMLResponse)
async def tasks_page(request: Request, user: User = Depends(require_user)):
    return templates.TemplateResponse("tasks.html", _ctx(request, user))


@router.get("/calendar", response_class=HTMLResponse)
async def calendar_page(request: Request, user: User = Depends(require_user)):
    return templates.TemplateResponse("calendar.html", _ctx(request, user))


@router.get("/habits", response_class=HTMLResponse)
async def habits_page(request: Request, user: User = Depends(require_user)):
    return templates.TemplateResponse("habits.html", _ctx(request, user))


@router.get("/analytics", response_class=HTMLResponse)
async def analytics_page(request: Request, user: User = Depends(require_user)):
    return templates.TemplateResponse("analytics.html", _ctx(request, user))


@router.get("/strategy", response_class=HTMLResponse)
async def strategy_page(request: Request, user: User = Depends(require_user)):
    return templates.TemplateResponse("strategy.html", _ctx(request, user))


@router.get("/inbox", response_class=HTMLResponse)
async def inbox_page(request: Request, user: User = Depends(require_user)):
    return templates.TemplateResponse("inbox.html", _ctx(request, user))


@router.get("/review", response_class=HTMLResponse)
async def review_page(request: Request, user: User = Depends(require_user)):
    return templates.TemplateResponse("review.html", _ctx(request, user))


@router.get("/senders", response_class=HTMLResponse)
async def senders_page(request: Request, user: User = Depends(require_user)):
    return templates.TemplateResponse("senders.html", _ctx(request, user))


@router.get("/calendar-insights", response_class=HTMLResponse)
async def calendar_insights_page(request: Request, user: User = Depends(require_user)):
    return templates.TemplateResponse("calendar_insights.html", _ctx(request, user))


@router.get("/integrations", response_class=HTMLResponse)
async def integrations_page(request: Request, user: User = Depends(require_user)):
    return templates.TemplateResponse("integrations.html", _ctx(request, user))


@router.get("/notes", response_class=HTMLResponse)
async def notes_page(request: Request, user: User = Depends(require_user)):
    return templates.TemplateResponse("notes.html", _ctx(request, user))


@router.get("/whatsapp", response_class=HTMLResponse)
async def whatsapp_page(request: Request, user: User = Depends(require_user)):
    return templates.TemplateResponse("whatsapp.html", _ctx(request, user))


@router.get("/team", response_class=HTMLResponse)
async def team_page(request: Request, user: User = Depends(require_user)):
    return templates.TemplateResponse("team.html", _ctx(request, user))


@router.get("/dossiers", response_class=HTMLResponse)
async def dossiers_page(request: Request, user: User = Depends(require_user)):
    return templates.TemplateResponse("dossiers.html", _ctx(request, user))


@router.get("/help", response_class=HTMLResponse)
async def help_page(request: Request, user: User = Depends(require_user)):
    return templates.TemplateResponse("help.html", _ctx(request, user))
