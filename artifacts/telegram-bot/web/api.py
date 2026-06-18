import json
from datetime import datetime, timedelta
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Request, Body
from sqlalchemy import select

from web.schemas import (
    TaskCreateBody, TaskUpdateBody, NoteCreateBody, HabitCreateBody,
    WhatsAppContactBody, WhatsAppAccountBody, WhatsAppSendBody,
    ActiveWorkspaceBody, WorkspacePatchBody, InvitationCreateBody,
    MemberRoleBody, InvitationAcceptBody, SenderRuleBody,
)
from services.audit import log_event


def _client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"

from database import AsyncSessionLocal
from database.models import (
    Task, Habit, HabitCompletion, User,
    IntegrationAccount, ExternalMessage, AISuggestion, SenderRule,
    Note, WhatsAppMessage,
    PROVIDER_GMAIL, PROVIDER_YANDEX, PROVIDER_GCAL,
    SUGG_NEEDS_CONFIRM, SUGG_SUGGESTED, SUGG_CREATED, SUGG_REJECTED,
    RULE_IMPORTANT, RULE_IGNORED,
)
from services import (
    get_tasks, get_task_by_id, create_task, mark_task_done, delete_task,
    get_habits, get_habit_by_id, create_habit, complete_habit,
    get_habit_completions_last_30_days,
    get_stats, parse_task_from_text,
    build_weekly_strategy, build_day_plan, get_director_advice,
    schedule_task_reminder, cancel_task_reminder, DEFAULT_REMINDER_MINUTES,
)
from services.suggestion_service import list_suggestions, confirm_suggestion, reject_suggestion
from services.sender_rules_service import upsert_rule, remove_rule, list_rules
from services.crypto import encrypt_json
from services.integrations import sync_account
from services.note_service import (
    create_note, list_notes, get_note, delete_note, search_notes,
)
from services.proofread_service import proofread_text, proofread_fields
from services.whatsapp_connector import (
    handle_webhook as wa_handle_webhook,
    list_messages as wa_list_messages,
    get_message as wa_get_message,
    list_accounts as wa_list_accounts,
    process_event as wa_process_event,
    VERIFY_TOKEN as WA_VERIFY_TOKEN,
    PROVIDER_WHATSAPP,
)
from services.whatsapp_business_connector import send_message as wa_send_message
from services.crypto import encrypt_json as _encrypt_json
from fastapi import Query
from fastapi.responses import PlainTextResponse
from web.auth import require_user

router = APIRouter(prefix="/api", tags=["api"])


@router.post("/ai/proofread")
async def ai_proofread_endpoint(
    payload: dict = Body(...),
    user: User = Depends(require_user),
):
    """Proofread free-text fields before saving content.

    Accepts either:
      {"text": "..."} → returns {original, corrected, changed}
      {"fields": {"title": "...", "description": "..."}} → returns
          {"fields": {"title": {original,corrected,changed}, ...},
           "any_changed": bool}
    """
    if "fields" in payload and isinstance(payload["fields"], dict):
        fields_in = {
            k: str(v or "") for k, v in payload["fields"].items()
            if isinstance(k, str)
        }
        result = await proofread_fields(fields_in)
        any_changed = any(v.get("changed") for v in result.values())
        return {"fields": result, "any_changed": any_changed}
    text = str(payload.get("text") or "")
    return await proofread_text(text)


def _serialize_task(task: Task) -> dict:
    return {
        "id": task.id,
        "title": task.title,
        "description": task.description,
        "category": task.category,
        "priority": task.priority,
        "deadline": task.deadline.isoformat() if task.deadline else None,
        "assignee": task.assignee,
        "is_done": task.is_done,
        "created_at": task.created_at.isoformat() if task.created_at else None,
        "completed_at": task.completed_at.isoformat() if task.completed_at else None,
        "postponed_count": task.postponed_count,
    }


def _serialize_habit(habit: Habit, completions_30: int = 0) -> dict:
    return {
        "id": habit.id,
        "name": habit.name,
        "description": habit.description,
        "frequency": habit.frequency,
        "current_streak": habit.current_streak,
        "best_streak": habit.best_streak,
        "completions_last_30_days": completions_30,
        "created_at": habit.created_at.isoformat() if habit.created_at else None,
    }


# ── TASKS ────────────────────────────────────────────────────────────────────

@router.get("/tasks")
async def list_tasks(
    request: Request,
    include_done: bool = True,
    user: User = Depends(require_user),
):
    async with AsyncSessionLocal() as session:
        # Re-fetch user inside this session
        result = await session.execute(select(User).where(User.id == user.id))
        u = result.scalar_one()
        tasks = await get_tasks(session, u, include_done=include_done)
    return [_serialize_task(t) for t in tasks]


@router.post("/tasks")
async def create_task_endpoint(
    request: Request,
    body: TaskCreateBody,
    user: User = Depends(require_user),
):
    use_ai = bool(body.ai_parse)
    deadline = body.deadline
    if isinstance(deadline, datetime) and deadline.tzinfo is not None:
        deadline = deadline.replace(tzinfo=None)

    if use_ai and body.text:
        parsed = await parse_task_from_text(body.text)
        title = parsed.get("title") or body.text[:100]
        description = parsed.get("description")
        category = parsed.get("category")
        priority = parsed.get("priority", "medium")
        deadline = parsed.get("deadline") or deadline
        if isinstance(deadline, datetime) and deadline.tzinfo is not None:
            deadline = deadline.astimezone(tz=None).replace(tzinfo=None)
        assignee = parsed.get("assignee")
    else:
        title = body.title
        if not title:
            raise HTTPException(400, "title required")
        description = body.description
        category = body.category
        priority = body.priority or "medium"
        assignee = body.assignee

    async with AsyncSessionLocal() as session:
        result = await session.execute(select(User).where(User.id == user.id))
        u = result.scalar_one()
        task = await create_task(
            session, u,
            title=title,
            description=description,
            category=category,
            priority=priority,
            deadline=deadline,
            assignee=assignee,
        )

    if task.deadline:
        schedule_task_reminder(task, user.telegram_id, DEFAULT_REMINDER_MINUTES)
    return _serialize_task(task)


@router.patch("/tasks/{task_id}")
async def update_task(
    task_id: int,
    body: TaskUpdateBody,
    user: User = Depends(require_user),
):
    data = body.model_dump(exclude_unset=True)
    async with AsyncSessionLocal() as session:
        result = await session.execute(select(User).where(User.id == user.id))
        u = result.scalar_one()
        task = await get_task_by_id(session, task_id, u)
        if not task:
            raise HTTPException(404, "task not found")

        for field in ("title", "description", "category", "priority", "assignee"):
            if field in data:
                setattr(task, field, data[field])

        if "deadline" in data:
            d = data["deadline"]
            if isinstance(d, datetime) and d.tzinfo is not None:
                d = d.replace(tzinfo=None)
            task.deadline = d

        if "is_done" in data:
            task.is_done = bool(data["is_done"])
            task.completed_at = datetime.utcnow() if task.is_done else None
            # Reset reminder guard when reopening an already-fired task
            if not task.is_done:
                task.reminder_sent_at = None

        await session.commit()
        await session.refresh(task)

    cancel_task_reminder(task.id)
    if task.deadline and not task.is_done:
        schedule_task_reminder(task, user.telegram_id, DEFAULT_REMINDER_MINUTES)
    return _serialize_task(task)


@router.delete("/tasks/{task_id}")
async def remove_task(task_id: int, user: User = Depends(require_user)):
    async with AsyncSessionLocal() as session:
        result = await session.execute(select(User).where(User.id == user.id))
        u = result.scalar_one()
        ok = await delete_task(session, task_id, u)
    if not ok:
        raise HTTPException(404, "task not found")
    cancel_task_reminder(task_id)
    return {"ok": True}


# ── HABITS ───────────────────────────────────────────────────────────────────

@router.get("/habits")
async def list_habits(user: User = Depends(require_user)):
    async with AsyncSessionLocal() as session:
        result = await session.execute(select(User).where(User.id == user.id))
        u = result.scalar_one()
        habits = await get_habits(session, u)
        out = []
        for h in habits:
            completions_30 = await get_habit_completions_last_30_days(session, h)
            out.append(_serialize_habit(h, completions_30))
    return out


@router.post("/habits")
async def create_habit_endpoint(
    body: HabitCreateBody,
    user: User = Depends(require_user),
):
    async with AsyncSessionLocal() as session:
        result = await session.execute(select(User).where(User.id == user.id))
        u = result.scalar_one()
        habit = await create_habit(
            session, u,
            name=body.name,
            description=body.description,
            frequency=body.frequency or "daily",
        )
    return _serialize_habit(habit)


@router.patch("/habits/{habit_id}")
async def patch_habit(
    habit_id: int,
    payload: dict = Body(default={}),
    user: User = Depends(require_user),
):
    async with AsyncSessionLocal() as session:
        result = await session.execute(select(User).where(User.id == user.id))
        u = result.scalar_one()
        habit = await get_habit_by_id(session, habit_id, u)
        if not habit:
            raise HTTPException(404, "habit not found")

        if payload.get("complete"):
            habit = await complete_habit(session, habit_id, u)
        else:
            for field in ("name", "description", "frequency"):
                if field in payload:
                    setattr(habit, field, payload[field])
            await session.commit()
            await session.refresh(habit)

        completions_30 = await get_habit_completions_last_30_days(session, habit)
    return _serialize_habit(habit, completions_30)


@router.delete("/habits/{habit_id}")
async def delete_habit(habit_id: int, user: User = Depends(require_user)):
    async with AsyncSessionLocal() as session:
        result = await session.execute(select(User).where(User.id == user.id))
        u = result.scalar_one()
        habit = await get_habit_by_id(session, habit_id, u)
        if not habit:
            raise HTTPException(404, "habit not found")
        await session.delete(habit)
        await session.commit()
    return {"ok": True}


# ── ANALYTICS / DASHBOARD / STRATEGY ─────────────────────────────────────────

@router.get("/analytics")
async def analytics(user: User = Depends(require_user)):
    async with AsyncSessionLocal() as session:
        result = await session.execute(select(User).where(User.id == user.id))
        u = result.scalar_one()
        stats = await get_stats(session, u)

        # Last 14 days completion timeline
        now = datetime.utcnow()
        timeline = []
        for i in range(13, -1, -1):
            day_start = (now - timedelta(days=i)).replace(hour=0, minute=0, second=0, microsecond=0)
            day_end = day_start + timedelta(days=1)
            res = await session.execute(
                select(Task).where(
                    Task.user_id == u.id,
                    Task.is_done == True,
                    Task.completed_at >= day_start,
                    Task.completed_at < day_end,
                )
            )
            count = len(res.scalars().all())
            timeline.append({
                "date": day_start.strftime("%d.%m"),
                "count": count,
            })

    return {**stats, "timeline_14d": timeline}


@router.get("/dashboard/summary")
async def dashboard_summary(user: User = Depends(require_user)):
    async with AsyncSessionLocal() as session:
        result = await session.execute(select(User).where(User.id == user.id))
        u = result.scalar_one()
        all_tasks = await get_tasks(session, u, include_done=False)
        habits = await get_habits(session, u)
        stats = await get_stats(session, u)

    now = datetime.utcnow()
    overdue = [t for t in all_tasks if t.deadline and t.deadline < now]
    high_priority = [t for t in all_tasks if t.priority in ("urgent", "high") and not t.is_done][:10]

    # Top focus task = highest priority + earliest deadline
    def task_score(t: Task):
        prio_w = {"urgent": 0, "high": 1, "medium": 2, "low": 3}.get(t.priority, 2)
        deadline_w = t.deadline.timestamp() if t.deadline else float("inf")
        return (prio_w, deadline_w)

    sortable = [t for t in all_tasks if not t.is_done]
    sortable.sort(key=task_score)
    focus = sortable[0] if sortable else None

    # AI recommendation (lightweight: just director's first paragraph)
    recommendation = None
    try:
        recommendation = await get_director_advice(all_tasks[:15], stats)
    except Exception as e:
        recommendation = f"AI временно недоступен: {e}"

    return {
        "focus": _serialize_task(focus) if focus else None,
        "overdue": [_serialize_task(t) for t in overdue],
        "high_priority": [_serialize_task(t) for t in high_priority],
        "habits": [_serialize_habit(h) for h in habits],
        "stats": stats,
        "recommendation": recommendation,
    }


@router.get("/strategy/current")
async def strategy(user: User = Depends(require_user)):
    async with AsyncSessionLocal() as session:
        result = await session.execute(select(User).where(User.id == user.id))
        u = result.scalar_one()
        tasks = await get_tasks(session, u, include_done=False)
        stats = await get_stats(session, u)
    try:
        text = await build_weekly_strategy(tasks, stats)
    except Exception as e:
        text = f"AI временно недоступен: {e}"
    return {"strategy": text, "tasks_count": len(tasks)}


@router.get("/plan/today")
async def plan_today(user: User = Depends(require_user)):
    async with AsyncSessionLocal() as session:
        result = await session.execute(select(User).where(User.id == user.id))
        u = result.scalar_one()
        tasks = await get_tasks(session, u, include_done=False)
    try:
        text = await build_day_plan(tasks)
    except Exception as e:
        text = f"AI временно недоступен: {e}"
    return {"plan": text}


# ─── INBOX INTELLIGENCE / SUGGESTIONS ────────────────────────────────────────

def _serialize_suggestion(s: AISuggestion) -> dict:
    payload = {}
    if s.payload_json:
        try:
            payload = json.loads(s.payload_json)
        except Exception:
            payload = {}
    return {
        "id": s.id,
        "status": s.status,
        "suggestion_type": s.suggestion_type,
        "source_badge": s.source_badge,
        "title": s.title,
        "summary": s.summary,
        "ai_reason": s.ai_reason,
        "confidence": s.confidence,
        "sender_email": s.sender_email,
        "payload": payload,
        "created_task_id": s.created_task_id,
        "created_at": s.created_at.isoformat() if s.created_at else None,
        "confirmed_at": s.confirmed_at.isoformat() if s.confirmed_at else None,
        "rejected_at": s.rejected_at.isoformat() if s.rejected_at else None,
    }


@router.get("/suggestions")
async def list_suggestions_endpoint(status: Optional[str] = None, user: User = Depends(require_user)):
    async with AsyncSessionLocal() as session:
        u = (await session.execute(select(User).where(User.id == user.id))).scalar_one()
        items = await list_suggestions(session, u, status=status, limit=200)
    return [_serialize_suggestion(s) for s in items]


@router.post("/suggestions/{sid}/confirm")
async def confirm_suggestion_endpoint(sid: int, request: Request, user: User = Depends(require_user)):
    async with AsyncSessionLocal() as session:
        u = (await session.execute(select(User).where(User.id == user.id))).scalar_one()
        task = await confirm_suggestion(session, sid, u)
    if not task:
        raise HTTPException(404, "suggestion not found or already finalized")
    log_event("suggestion.confirm", user_id=user.id, target_type="suggestion",
              target_id=sid, metadata={"task_id": task.id},
              request_ip=_client_ip(request))
    return {"ok": True, "task_id": task.id}


@router.post("/suggestions/{sid}/reject")
async def reject_suggestion_endpoint(sid: int, request: Request, user: User = Depends(require_user)):
    async with AsyncSessionLocal() as session:
        u = (await session.execute(select(User).where(User.id == user.id))).scalar_one()
        ok = await reject_suggestion(session, sid, u)
    if not ok:
        raise HTTPException(404, "suggestion not found or already finalized")
    log_event("suggestion.reject", user_id=user.id, target_type="suggestion",
              target_id=sid, request_ip=_client_ip(request))
    return {"ok": True}


# ─── SENDER RULES ────────────────────────────────────────────────────────────

def _serialize_rule(r: SenderRule) -> dict:
    return {"id": r.id, "sender_email": r.sender_email, "rule_type": r.rule_type,
            "notes": r.notes, "created_at": r.created_at.isoformat() if r.created_at else None}


@router.get("/senders")
async def list_senders(rule_type: Optional[str] = None, user: User = Depends(require_user)):
    async with AsyncSessionLocal() as session:
        u = (await session.execute(select(User).where(User.id == user.id))).scalar_one()
        rules = await list_rules(session, u, rule_type=rule_type)
    return [_serialize_rule(r) for r in rules]


@router.post("/senders")
async def add_sender(payload: dict = Body(...), user: User = Depends(require_user)):
    email = (payload.get("sender_email") or "").strip().lower()
    rule_type = payload.get("rule_type")
    notes = payload.get("notes")
    if not email or "@" not in email or rule_type not in (RULE_IMPORTANT, RULE_IGNORED):
        raise HTTPException(400, "sender_email and valid rule_type required")
    if len(email) > 320 or (notes and len(str(notes)) > 1000):
        raise HTTPException(400, "field length exceeded")
    async with AsyncSessionLocal() as session:
        u = (await session.execute(select(User).where(User.id == user.id))).scalar_one()
        rule = await upsert_rule(session, u, email, rule_type, notes)
    return _serialize_rule(rule)


@router.delete("/senders/{sender_email}")
async def del_sender(sender_email: str, user: User = Depends(require_user)):
    async with AsyncSessionLocal() as session:
        u = (await session.execute(select(User).where(User.id == user.id))).scalar_one()
        ok = await remove_rule(session, u, sender_email)
    if not ok:
        raise HTTPException(404, "rule not found")
    return {"ok": True}


# ─── INTEGRATIONS ────────────────────────────────────────────────────────────

def _serialize_integration(a: IntegrationAccount) -> dict:
    return {
        "id": a.id,
        "provider": a.provider,
        "account_email": a.account_email,
        "status": a.status,
        "last_error": a.last_error,
        "last_sync_at": a.last_sync_at.isoformat() if a.last_sync_at else None,
        "created_at": a.created_at.isoformat() if a.created_at else None,
    }


@router.get("/integrations")
async def list_integrations(user: User = Depends(require_user)):
    async with AsyncSessionLocal() as session:
        u = (await session.execute(select(User).where(User.id == user.id))).scalar_one()
        res = await session.execute(
            select(IntegrationAccount).where(IntegrationAccount.user_id == u.id).order_by(IntegrationAccount.id.desc())
        )
        accs = res.scalars().all()
    return [_serialize_integration(a) for a in accs]


@router.post("/integrations")
async def add_integration(request: Request, payload: dict = Body(...), user: User = Depends(require_user)):
    provider = payload.get("provider")
    account_email = (payload.get("account_email") or "").strip()
    creds = payload.get("credentials") or {}
    if provider not in (PROVIDER_GMAIL, PROVIDER_YANDEX, PROVIDER_GCAL):
        raise HTTPException(400, "invalid provider")
    if not account_email or len(account_email) > 320:
        raise HTTPException(400, "account_email required (≤320 chars)")
    if not isinstance(creds, dict):
        raise HTTPException(400, "credentials must be an object")
    if provider in (PROVIDER_GMAIL, PROVIDER_GCAL):
        for key in ("client_id", "client_secret", "refresh_token"):
            if not creds.get(key):
                raise HTTPException(400, f"credentials.{key} required")
    if provider == PROVIDER_YANDEX:
        for key in ("login", "app_password"):
            if not creds.get(key):
                raise HTTPException(400, f"credentials.{key} required")
    async with AsyncSessionLocal() as session:
        u = (await session.execute(select(User).where(User.id == user.id))).scalar_one()
        res = await session.execute(
            select(IntegrationAccount).where(
                IntegrationAccount.user_id == u.id,
                IntegrationAccount.provider == provider,
                IntegrationAccount.account_email == account_email,
            )
        )
        existing = res.scalar_one_or_none()
        if existing:
            existing.credentials_enc = encrypt_json(creds)
            existing.status = "active"
            existing.last_error = None
            await session.commit()
            await session.refresh(existing)
            acc = existing
        else:
            acc = IntegrationAccount(
                user_id=u.id, provider=provider, account_email=account_email,
                credentials_enc=encrypt_json(creds), status="active",
            )
            session.add(acc)
            await session.commit()
            await session.refresh(acc)
    log_event("integration.upsert", user_id=user.id, target_type="integration",
              target_id=acc.id, metadata={"provider": provider, "account_email": account_email},
              request_ip=_client_ip(request))
    return _serialize_integration(acc)


@router.delete("/integrations/{aid}")
async def delete_integration(aid: int, request: Request, user: User = Depends(require_user)):
    async with AsyncSessionLocal() as session:
        u = (await session.execute(select(User).where(User.id == user.id))).scalar_one()
        res = await session.execute(
            select(IntegrationAccount).where(IntegrationAccount.id == aid, IntegrationAccount.user_id == u.id)
        )
        acc = res.scalar_one_or_none()
        if not acc:
            raise HTTPException(404, "not found")
        provider = acc.provider
        account_email = acc.account_email
        await session.delete(acc)
        await session.commit()
    log_event("integration.delete", user_id=user.id, target_type="integration",
              target_id=aid, metadata={"provider": provider, "account_email": account_email},
              request_ip=_client_ip(request))
    return {"ok": True}


@router.post("/integrations/{aid}/sync")
async def trigger_sync(aid: int, user: User = Depends(require_user)):
    async with AsyncSessionLocal() as session:
        u = (await session.execute(select(User).where(User.id == user.id))).scalar_one()
        res = await session.execute(
            select(IntegrationAccount).where(IntegrationAccount.id == aid, IntegrationAccount.user_id == u.id)
        )
        acc = res.scalar_one_or_none()
        if not acc:
            raise HTTPException(404, "not found")
    n = await sync_account(aid)
    return {"ok": True, "new_items": n}


# ─── CALENDAR INSIGHTS ───────────────────────────────────────────────────────

@router.get("/calendar/insights")
async def calendar_insights(user: User = Depends(require_user)):
    """Aggregate upcoming events from external_messages (kind=event)."""
    now = datetime.utcnow()
    horizon = now + timedelta(days=14)
    async with AsyncSessionLocal() as session:
        u = (await session.execute(select(User).where(User.id == user.id))).scalar_one()
        res = await session.execute(
            select(ExternalMessage).where(
                ExternalMessage.user_id == u.id,
                ExternalMessage.kind == "event",
                ExternalMessage.starts_at != None,
                ExternalMessage.starts_at >= now,
                ExternalMessage.starts_at <= horizon,
            ).order_by(ExternalMessage.starts_at.asc())
        )
        events = res.scalars().all()

    by_day = {}
    overloaded_days = []
    conflicts = []
    prev = None
    for e in events:
        day = e.starts_at.strftime("%Y-%m-%d")
        by_day.setdefault(day, []).append({
            "id": e.id, "title": e.subject_or_title,
            "starts_at": e.starts_at.isoformat(),
            "ends_at": e.ends_at.isoformat() if e.ends_at else None,
        })
        if prev and prev.ends_at and e.starts_at < prev.ends_at:
            conflicts.append({"a": prev.subject_or_title, "b": e.subject_or_title,
                              "at": e.starts_at.isoformat()})
        prev = e
    for day, evs in by_day.items():
        if len(evs) >= 5:
            overloaded_days.append({"date": day, "count": len(evs)})

    return {
        "events_count": len(events),
        "by_day": by_day,
        "overloaded_days": overloaded_days,
        "conflicts": conflicts,
    }


# ─── NOTES ───────────────────────────────────────────────────────────────────

def _serialize_note(n: Note) -> dict:
    structured = {}
    if n.structured_json:
        try:
            structured = json.loads(n.structured_json)
        except Exception:
            structured = {}
    return {
        "id": n.id,
        "raw_text": n.raw_text,
        "summary": n.summary,
        "tags": [t.strip() for t in (n.tags_csv or "").split(",") if t.strip()],
        "key_points": structured.get("key_points") or [],
        "action_items": structured.get("action_items") or [],
        "has_action_items": n.has_action_items,
        "is_important": n.is_important,
        "created_at": n.created_at.isoformat() if n.created_at else None,
    }


@router.get("/notes")
async def notes_list(
    only_action_items: bool = False,
    only_important: bool = False,
    user: User = Depends(require_user),
):
    async with AsyncSessionLocal() as session:
        u = (await session.execute(select(User).where(User.id == user.id))).scalar_one()
        items = await list_notes(
            session, u, limit=200,
            only_action_items=only_action_items,
            only_important=only_important,
        )
    return [_serialize_note(n) for n in items]


@router.post("/notes")
async def notes_create(body: NoteCreateBody, user: User = Depends(require_user)):
    text = body.get_text()
    if not text:
        raise HTTPException(400, "text required")
    async with AsyncSessionLocal() as session:
        u = (await session.execute(select(User).where(User.id == user.id))).scalar_one()
        try:
            note = await create_note(session, u, text)
        except Exception as e:
            raise HTTPException(500, f"AI processing failed: {e}")
    return _serialize_note(note)


@router.get("/notes/search")
async def notes_search(q: str = Query(..., min_length=1), user: User = Depends(require_user)):
    async with AsyncSessionLocal() as session:
        u = (await session.execute(select(User).where(User.id == user.id))).scalar_one()
        results = await search_notes(session, u, q, limit=20)
    return [
        {**_serialize_note(r["note"]), "_score": round(r.get("score", 0.0), 3)}
        for r in results
    ]


@router.get("/notes/{note_id}")
async def notes_get(note_id: int, user: User = Depends(require_user)):
    async with AsyncSessionLocal() as session:
        u = (await session.execute(select(User).where(User.id == user.id))).scalar_one()
        n = await get_note(session, note_id, u)
    if not n:
        raise HTTPException(404, "note not found")
    return _serialize_note(n)


@router.delete("/notes/{note_id}")
async def notes_delete(note_id: int, user: User = Depends(require_user)):
    async with AsyncSessionLocal() as session:
        u = (await session.execute(select(User).where(User.id == user.id))).scalar_one()
        ok = await delete_note(session, note_id, u)
    if not ok:
        raise HTTPException(404, "note not found")
    return {"ok": True}


# ─── WHATSAPP BUSINESS ────────────────────────────────────────────────────────

def _serialize_wa(m: WhatsAppMessage) -> dict:
    return {
        "id": m.id,
        "external_id": m.external_id,
        "sender": m.sender,
        "sender_phone": m.sender_phone,
        "sender_name": m.sender_name,
        "phone_number_id": m.phone_number_id,
        "text": m.text,
        "wa_message_type": m.wa_message_type or "text",
        "media_url": m.media_url,
        "media_mime": m.media_mime,
        "is_outbound": bool(m.is_outbound),
        "delivery_status": m.delivery_status,
        "error_text": m.error_text,
        "received_at": m.received_at.isoformat() if m.received_at else None,
        "ai_processed": m.ai_processed,
        "suggestion_id": m.suggestion_id,
    }


@router.get("/whatsapp/messages")
async def whatsapp_messages(user: User = Depends(require_user)):
    async with AsyncSessionLocal() as session:
        u = (await session.execute(select(User).where(User.id == user.id))).scalar_one()
        msgs = await wa_list_messages(session, u, limit=100)
    return [_serialize_wa(m) for m in msgs]


@router.get("/whatsapp/messages/{mid}")
async def whatsapp_message_detail(mid: int, user: User = Depends(require_user)):
    async with AsyncSessionLocal() as session:
        u = (await session.execute(select(User).where(User.id == user.id))).scalar_one()
        m = await wa_get_message(session, u, mid)
        if not m:
            raise HTTPException(404, "not found")
        sugg = None
        if m.suggestion_id:
            sres = await session.execute(select(AISuggestion).where(AISuggestion.id == m.suggestion_id))
            s = sres.scalar_one_or_none()
            if s:
                sugg = {
                    "id": s.id, "status": s.status, "title": s.title,
                    "summary": s.summary, "ai_reason": s.ai_reason,
                    "confidence": s.confidence, "source_badge": s.source_badge,
                }
    return {**_serialize_wa(m), "suggestion": sugg, "metadata": m.metadata_json}


@router.get("/whatsapp/review")
async def whatsapp_review(user: User = Depends(require_user)):
    """AI suggestions originating from WhatsApp that need confirmation."""
    async with AsyncSessionLocal() as session:
        res = await session.execute(
            select(AISuggestion).where(
                AISuggestion.user_id == user.id,
                AISuggestion.source_badge == "whatsapp",
                AISuggestion.status == SUGG_NEEDS_CONFIRM,
            ).order_by(AISuggestion.created_at.desc()).limit(50)
        )
        items = res.scalars().all()
    return [
        {
            "id": s.id, "title": s.title, "summary": s.summary,
            "ai_reason": s.ai_reason, "confidence": s.confidence,
            "sender": s.sender_email, "status": s.status,
            "payload": json.loads(s.payload_json) if s.payload_json else {},
            "created_at": s.created_at.isoformat() if s.created_at else None,
        }
        for s in items
    ]


@router.get("/whatsapp/contacts/important")
async def whatsapp_contacts_important(user: User = Depends(require_user)):
    async with AsyncSessionLocal() as session:
        rules = await list_rules(session, user, rule_type=RULE_IMPORTANT)
    return [
        {"id": r.id, "phone": r.sender_email, "notes": r.notes}
        for r in rules if r.sender_email and "@" not in r.sender_email
    ]


@router.get("/whatsapp/contacts/ignored")
async def whatsapp_contacts_ignored(user: User = Depends(require_user)):
    async with AsyncSessionLocal() as session:
        rules = await list_rules(session, user, rule_type=RULE_IGNORED)
    return [
        {"id": r.id, "phone": r.sender_email, "notes": r.notes}
        for r in rules if r.sender_email and "@" not in r.sender_email
    ]


@router.post("/whatsapp/contacts/important")
async def whatsapp_contact_mark_important(
    body: WhatsAppContactBody, user: User = Depends(require_user),
):
    async with AsyncSessionLocal() as session:
        await upsert_rule(session, user, body.phone, RULE_IMPORTANT, notes=body.notes)
    return {"ok": True}


@router.post("/whatsapp/contacts/ignore")
async def whatsapp_contact_mark_ignore(
    body: WhatsAppContactBody, user: User = Depends(require_user),
):
    async with AsyncSessionLocal() as session:
        await upsert_rule(session, user, body.phone, RULE_IGNORED, notes=body.notes)
    return {"ok": True}


@router.delete("/whatsapp/contacts/rules/{rid}")
async def whatsapp_contact_remove(rid: int, user: User = Depends(require_user)):
    async with AsyncSessionLocal() as session:
        res = await session.execute(
            select(SenderRule).where(SenderRule.id == rid, SenderRule.user_id == user.id)
        )
        r = res.scalar_one_or_none()
        if not r:
            raise HTTPException(404, "not found")
        phone = r.sender_email
        await remove_rule(session, user, phone)
    return {"ok": True}


@router.get("/whatsapp/accounts")
async def whatsapp_accounts(user: User = Depends(require_user)):
    async with AsyncSessionLocal() as session:
        accs = await wa_list_accounts(session, user)
    return [
        {
            "id": a.id, "phone_number_id": a.account_email,
            "status": a.status, "workspace_id": a.workspace_id,
            "last_error": a.last_error,
            "created_at": a.created_at.isoformat() if a.created_at else None,
        }
        for a in accs
    ]


@router.post("/whatsapp/accounts")
async def whatsapp_account_register(
    body: WhatsAppAccountBody, request: Request, user: User = Depends(require_user),
):
    """Register a WhatsApp Business phone number with this workspace."""
    pnid = body.phone_number_id
    creds = {
        "access_token": body.access_token,
        "business_account_id": body.business_account_id,
        "verify_token": body.verify_token,
    }
    async with AsyncSessionLocal() as session:
        u = (await session.execute(select(User).where(User.id == user.id))).scalar_one()
        # Upsert
        res = await session.execute(
            select(IntegrationAccount).where(
                IntegrationAccount.user_id == u.id,
                IntegrationAccount.provider == PROVIDER_WHATSAPP,
                IntegrationAccount.account_email == pnid,
            )
        )
        acc = res.scalar_one_or_none()
        if acc:
            acc.credentials_enc = _encrypt_json(creds)
            acc.status = "active"
            acc.last_error = None
        else:
            acc = IntegrationAccount(
                user_id=u.id,
                workspace_id=body.workspace_id,
                provider=PROVIDER_WHATSAPP,
                account_email=pnid,
                credentials_enc=_encrypt_json(creds),
                status="active",
            )
            session.add(acc)
        await session.commit()
        await session.refresh(acc)
    log_event("whatsapp.account.upsert", user_id=user.id, target_type="wa_account",
              target_id=acc.id, metadata={"phone_number_id": pnid},
              request_ip=_client_ip(request))
    return {"ok": True, "id": acc.id, "phone_number_id": acc.account_email}


@router.delete("/whatsapp/accounts/{aid}")
async def whatsapp_account_delete(aid: int, user: User = Depends(require_user)):
    async with AsyncSessionLocal() as session:
        res = await session.execute(
            select(IntegrationAccount).where(
                IntegrationAccount.id == aid,
                IntegrationAccount.user_id == user.id,
                IntegrationAccount.provider == PROVIDER_WHATSAPP,
            )
        )
        acc = res.scalar_one_or_none()
        if not acc:
            raise HTTPException(404, "not found")
        await session.delete(acc)
        await session.commit()
    return {"ok": True}


@router.post("/whatsapp/send")
async def whatsapp_send(
    body: WhatsAppSendBody, request: Request, user: User = Depends(require_user),
):
    async with AsyncSessionLocal() as session:
        u = (await session.execute(select(User).where(User.id == user.id))).scalar_one()
    res = await wa_send_message(u, body.to, body.text)
    log_event("whatsapp.send", user_id=user.id, outcome="ok" if res.get("ok") else "error",
              target_type="wa_message", metadata={"to": body.to[-4:], "len": len(body.text)},
              request_ip=_client_ip(request))
    if not res.get("ok"):
        raise HTTPException(502, res.get("error") or "send failed")
    return res


# ─── WHATSAPP WEBHOOK (public, no auth — protected by HMAC) ──────────────────

@router.get("/whatsapp/webhook", response_class=PlainTextResponse)
async def whatsapp_webhook_verify(request: Request):
    """Meta WhatsApp Cloud API webhook verification handshake."""
    params = request.query_params
    mode = params.get("hub.mode")
    token = params.get("hub.verify_token")
    challenge = params.get("hub.challenge", "")
    if mode == "subscribe" and WA_VERIFY_TOKEN and token == WA_VERIFY_TOKEN:
        logger.info("whatsapp.webhook.verify ok")
        return PlainTextResponse(challenge, status_code=200)
    # Surface why verification failed so prod env-var issues are diagnosable
    # without leaking the actual token value.
    reason = (
        "no_mode" if mode != "subscribe"
        else "server_token_unset" if not WA_VERIFY_TOKEN
        else "token_mismatch" if token != WA_VERIFY_TOKEN
        else "unknown"
    )
    logger.warning(
        "whatsapp.webhook.verify failed reason=%s mode=%s token_provided=%s server_token_set=%s",
        reason, mode, bool(token), bool(WA_VERIFY_TOKEN),
    )
    raise HTTPException(403, f"verification failed: {reason}")


@router.post("/whatsapp/webhook")
async def whatsapp_webhook_receive(request: Request):
    """Receive WhatsApp messages and status updates.

    - Verifies X-Hub-Signature-256 against WHATSAPP_APP_SECRET.
    - Dedups by SHA256(body) → safe against Meta's automatic retries.
    - Persists raw payload for audit.
    """
    raw = await request.body()
    signature = request.headers.get("x-hub-signature-256") or request.headers.get("X-Hub-Signature-256")
    result = await wa_process_event(raw, signature)
    if not result.get("signature_valid", True):
        raise HTTPException(401, "invalid signature")
    return result


# ─── MOBILE-READY API ALIASES (/api/mobile/whatsapp/*) ───────────────────────
# Mirror the WhatsApp surface under a /mobile/ prefix so the future Flutter
# app has a stable, namespaced contract. Auth/permissions are identical.

@router.get("/mobile/whatsapp/inbox")
async def mobile_whatsapp_inbox(user: User = Depends(require_user)):
    return await whatsapp_messages(user)


@router.get("/mobile/whatsapp/review")
async def mobile_whatsapp_review(user: User = Depends(require_user)):
    return await whatsapp_review(user)


@router.get("/mobile/whatsapp/message/{mid}")
async def mobile_whatsapp_message(mid: int, user: User = Depends(require_user)):
    return await whatsapp_message_detail(mid, user)


@router.get("/mobile/whatsapp/contacts/important")
async def mobile_whatsapp_contacts_important(user: User = Depends(require_user)):
    return await whatsapp_contacts_important(user)


@router.get("/mobile/whatsapp/contacts/ignored")
async def mobile_whatsapp_contacts_ignored(user: User = Depends(require_user)):
    return await whatsapp_contacts_ignored(user)


@router.post("/mobile/whatsapp/contacts/important")
async def mobile_whatsapp_contacts_mark_important(
    body: WhatsAppContactBody, user: User = Depends(require_user),
):
    return await whatsapp_contact_mark_important(body, user)


@router.post("/mobile/whatsapp/contacts/ignore")
async def mobile_whatsapp_contacts_mark_ignore(
    body: WhatsAppContactBody, user: User = Depends(require_user),
):
    return await whatsapp_contact_mark_ignore(body, user)


@router.delete("/mobile/whatsapp/contacts/rules/{rid}")
async def mobile_whatsapp_contacts_remove(rid: int, user: User = Depends(require_user)):
    return await whatsapp_contact_remove(rid, user)


@router.post("/mobile/whatsapp/suggestions/{sid}/confirm")
async def mobile_whatsapp_confirm(sid: int, user: User = Depends(require_user)):
    """Reuses the existing suggestion confirm flow."""
    async with AsyncSessionLocal() as session:
        u = (await session.execute(select(User).where(User.id == user.id))).scalar_one()
        task = await confirm_suggestion(session, sid, u)
    if not task:
        raise HTTPException(404, "suggestion not found")
    return {"ok": True, "task_id": task.id}


@router.post("/mobile/whatsapp/suggestions/{sid}/reject")
async def mobile_whatsapp_reject(sid: int, user: User = Depends(require_user)):
    async with AsyncSessionLocal() as session:
        u = (await session.execute(select(User).where(User.id == user.id))).scalar_one()
        ok = await reject_suggestion(session, sid, u)
    if not ok:
        raise HTTPException(404, "suggestion not found")
    return {"ok": True}


# ─── WORKSPACES / MEMBERS / INVITATIONS (multi-tenant) ───────────────────────

from web.auth import require_context, require_permission, AuthContext, SESSION_KEY_WORKSPACE_ID
from services import permissions as P
from services.workspace_service import (
    list_user_workspaces, list_members, list_invitations,
    create_invitation, revoke_invitation, accept_invitation,
    update_member_role, remove_member, get_membership, get_workspace,
)
from database.models import (
    Workspace as _Workspace, WorkspaceMember as _WSMember, Invitation as _Invitation,
    ROLE_OWNER as _ROLE_OWNER, ROLE_ASSISTANT as _ROLE_ASSISTANT,
    ROLE_MEMBER as _ROLE_MEMBER, ROLE_VIEWER as _ROLE_VIEWER, ALL_ROLES as _ALL_ROLES,
)


def _serialize_workspace(w: _Workspace, role: str | None = None) -> dict:
    return {
        "id": w.id,
        "name": w.name,
        "slug": w.slug,
        "is_personal": bool(w.is_personal),
        "owner_user_id": w.owner_user_id,
        "role": role,
        "created_at": w.created_at.isoformat() if w.created_at else None,
    }


def _serialize_member(m: _WSMember, u: User) -> dict:
    return {
        "id": m.id,
        "user_id": m.user_id,
        "telegram_id": u.telegram_id,
        "first_name": u.first_name,
        "username": u.username,
        "display_name": u.display_name or u.first_name,
        "email": u.email,
        "role": m.role,
        "role_label": P.role_label(m.role),
        "status": m.status,
        "joined_at": m.joined_at.isoformat() if m.joined_at else None,
    }


def _serialize_invitation(inv: _Invitation) -> dict:
    return {
        "id": inv.id,
        "role": inv.role,
        "role_label": P.role_label(inv.role),
        "email": inv.email,
        "phone": inv.phone,
        "telegram_id": inv.telegram_id,
        "token": inv.token,
        "status": inv.status,
        "expires_at": inv.expires_at.isoformat() if inv.expires_at else None,
        "created_at": inv.created_at.isoformat() if inv.created_at else None,
        "accepted_at": inv.accepted_at.isoformat() if inv.accepted_at else None,
    }


@router.get("/me")
async def me_endpoint(ctx: AuthContext = Depends(require_context)):
    return {
        "user": {
            "id": ctx.user.id,
            "telegram_id": ctx.user.telegram_id,
            "first_name": ctx.user.first_name,
            "username": ctx.user.username,
            "email": ctx.user.email,
            "display_name": ctx.user.display_name or ctx.user.first_name,
        },
        "workspace": _serialize_workspace(ctx.workspace, role=ctx.role),
        "role": ctx.role,
        "role_label": P.role_label(ctx.role),
        "permissions": P.permissions_for_role(ctx.role),
    }


@router.get("/me/workspaces")
async def me_workspaces(ctx: AuthContext = Depends(require_context)):
    async with AsyncSessionLocal() as session:
        u = (await session.execute(select(User).where(User.id == ctx.user.id))).scalar_one()
        items = await list_user_workspaces(session, u)
    return [_serialize_workspace(w, role=role) for (w, role) in items]


@router.post("/me/active_workspace")
async def switch_active_workspace(
    request: Request,
    body: ActiveWorkspaceBody,
    user: User = Depends(require_user),
):
    """Switch the session's active workspace; user must be a member."""
    wid = body.workspace_id
    async with AsyncSessionLocal() as session:
        m = await get_membership(session, workspace_id=wid, user_id=user.id)
    if not m:
        raise HTTPException(403, "not_a_member")
    request.session[SESSION_KEY_WORKSPACE_ID] = wid
    log_event("workspace.switch", user_id=user.id, workspace_id=wid,
              request_ip=_client_ip(request))
    return {"ok": True, "workspace_id": wid}


@router.get("/workspaces/current")
async def workspace_current(ctx: AuthContext = Depends(require_context)):
    return _serialize_workspace(ctx.workspace, role=ctx.role)


@router.patch("/workspaces/current")
async def workspace_update(
    body: WorkspacePatchBody,
    ctx: AuthContext = Depends(require_permission(P.A_WS_SETTINGS)),
):
    async with AsyncSessionLocal() as session:
        ws = await get_workspace(session, ctx.workspace.id)
        if not ws:
            raise HTTPException(404, "workspace not found")
        ws.name = body.name[:255]
        await session.commit()
        await session.refresh(ws)
    return _serialize_workspace(ws, role=ctx.role)


# ── Members ──
@router.get("/workspaces/current/members")
async def workspace_members(ctx: AuthContext = Depends(require_context)):
    async with AsyncSessionLocal() as session:
        items = await list_members(session, ctx.workspace.id)
    return [_serialize_member(m, u) for (m, u) in items]


@router.patch("/workspaces/current/members/{member_id}")
async def workspace_member_role(
    member_id: int,
    body: MemberRoleBody,
    request: Request,
    ctx: AuthContext = Depends(require_permission(P.A_WS_CHANGE_ROLE)),
):
    if body.role not in _ALL_ROLES:
        raise HTTPException(400, "invalid role")
    async with AsyncSessionLocal() as session:
        m = await update_member_role(
            session, member_id=member_id, workspace_id=ctx.workspace.id, role=body.role
        )
        if not m:
            raise HTTPException(400, "cannot update member (owner cannot be downgraded?)")
        u = (await session.execute(select(User).where(User.id == m.user_id))).scalar_one()
    log_event("workspace.member.role_change", user_id=ctx.user.id,
              workspace_id=ctx.workspace.id, target_type="member", target_id=member_id,
              metadata={"new_role": body.role}, request_ip=_client_ip(request))
    return _serialize_member(m, u)


@router.delete("/workspaces/current/members/{member_id}")
async def workspace_member_remove(
    member_id: int,
    ctx: AuthContext = Depends(require_permission(P.A_WS_REMOVE_MEMBER)),
):
    async with AsyncSessionLocal() as session:
        ok = await remove_member(
            session, member_id=member_id, workspace_id=ctx.workspace.id
        )
    if not ok:
        raise HTTPException(400, "cannot remove (owner or unknown member)")
    return {"ok": True}


# ── Invitations ──
@router.get("/workspaces/current/invitations")
async def workspace_invites_list(
    ctx: AuthContext = Depends(require_permission(P.A_WS_INVITE)),
    only_pending: bool = True,
):
    async with AsyncSessionLocal() as session:
        items = await list_invitations(session, ctx.workspace.id, only_pending=only_pending)
    return [_serialize_invitation(i) for i in items]


@router.post("/workspaces/current/invitations")
async def workspace_invite_create(
    body: InvitationCreateBody,
    request: Request,
    ctx: AuthContext = Depends(require_permission(P.A_WS_INVITE)),
):
    role = body.role or _ROLE_ASSISTANT
    if role not in _ALL_ROLES or role == _ROLE_OWNER:
        raise HTTPException(400, "invalid role")
    email = (body.email or "").strip().lower() or None
    phone = (body.phone or "").strip() or None
    tg = body.telegram_id
    if not (email or phone or tg):
        raise HTTPException(400, "provide email, phone, or telegram_id")
    async with AsyncSessionLocal() as session:
        inv = await create_invitation(
            session,
            workspace_id=ctx.workspace.id,
            invited_by_user_id=ctx.user.id,
            role=role,
            email=email,
            phone=phone,
            telegram_id=tg,
        )
    log_event("workspace.invitation.create", user_id=ctx.user.id,
              workspace_id=ctx.workspace.id, target_type="invitation", target_id=inv.id,
              metadata={"role": role, "has_email": bool(email),
                        "has_phone": bool(phone), "has_tg": bool(tg)},
              request_ip=_client_ip(request))
    return _serialize_invitation(inv)


@router.delete("/workspaces/current/invitations/{invitation_id}")
async def workspace_invite_revoke(
    invitation_id: int,
    ctx: AuthContext = Depends(require_permission(P.A_WS_INVITE)),
):
    async with AsyncSessionLocal() as session:
        ok = await revoke_invitation(
            session, invitation_id=invitation_id, workspace_id=ctx.workspace.id
        )
    if not ok:
        raise HTTPException(404, "invitation not found")
    return {"ok": True}


@router.post("/invitations/accept")
async def invitation_accept(
    body: InvitationAcceptBody,
    request: Request,
    user: User = Depends(require_user),
):
    async with AsyncSessionLocal() as session:
        u = (await session.execute(select(User).where(User.id == user.id))).scalar_one()
        membership = await accept_invitation(session, token=body.token, accepting_user=u)
    if not membership:
        log_event("workspace.invitation.accept", user_id=user.id, outcome="invalid",
                  request_ip=_client_ip(request))
        raise HTTPException(400, "invalid, expired, or wrong-recipient invitation")
    log_event("workspace.invitation.accept", user_id=user.id,
              workspace_id=membership.workspace_id,
              metadata={"role": membership.role}, request_ip=_client_ip(request))
    return {
        "ok": True,
        "workspace_id": membership.workspace_id,
        "role": membership.role,
    }


# ─── Operational HQ (May 2026) ───────────────────────────────────────────────
from services.unified_inbox_service import (
    list_inbox as _list_inbox,
    get_inbox_item as _get_inbox_item,
    mark_processed as _mark_inbox_processed,
)
from services.action_center_service import (
    list_pending_actions as _list_pending_actions,
    get_action as _get_action,
    approve_action as _approve_action,
    reject_action as _reject_action,
    execute_action as _execute_action,
)
from services.project_service import (
    list_projects as _list_projects,
    create_project as _create_project,
    find_project_by_name as _find_project,
)
from services.contact_service import list_contacts as _list_contacts
from services.document_service import list_documents as _list_documents
from services.daily_brief_service import (
    build_daily_brief as _build_daily_brief,
    build_project_brief as _build_project_brief,
)


def _inbox_dto(i):
    return {
        "id": i.id, "source": i.source, "subject": i.subject,
        "snippet": i.body_snippet, "sender_name": i.sender_name,
        "sender_email": i.sender_email, "sender_phone": i.sender_phone,
        "category": i.category, "status": i.status,
        "importance_score": i.importance_score,
        "received_at": i.received_at.isoformat() if i.received_at else None,
        "has_attachments": i.has_attachments,
        "project_id": i.project_id, "contact_id": i.contact_id,
        "task_id": i.task_id, "document_id": i.document_id,
    }


def _action_dto(a):
    payload = None
    if a.proposed_payload_json:
        try:
            payload = json.loads(a.proposed_payload_json)
        except Exception:
            payload = None
    return {
        "id": a.id, "action_type": a.action_type, "title": a.title,
        "description": a.description, "status": a.status,
        "risk_level": a.risk_level, "confidence": float(a.confidence or 0),
        "reason_short": a.reason_short, "requires_approval": a.requires_approval,
        "inbox_item_id": a.inbox_item_id, "project_id": a.project_id,
        "contact_id": a.contact_id, "document_id": a.document_id,
        "created_task_id": a.created_task_id, "proposed_payload": payload,
        "created_at": a.created_at.isoformat() if a.created_at else None,
    }


def _project_dto(p):
    return {
        "id": p.id, "name": p.name, "description": p.description,
        "status": p.status, "priority": p.priority,
        "tags": json.loads(p.tags_json) if p.tags_json else [],
        "aliases": json.loads(p.aliases_json) if p.aliases_json else [],
    }


def _contact_dto(c):
    return {
        "id": c.id, "name": c.name, "company": c.company, "email": c.email,
        "phone": c.phone, "sender_type": c.sender_type, "is_human": c.is_human,
        "importance_level": c.importance_level,
        "interaction_count": c.interaction_count,
        "last_interaction_at": c.last_interaction_at.isoformat() if c.last_interaction_at else None,
        "default_project_id": c.default_project_id,
    }


def _doc_dto(d):
    return {
        "id": d.id, "filename": d.filename, "title": d.title,
        "document_type": d.document_type, "mime_type": d.mime_type,
        "status": d.status, "summary": d.summary,
        "project_id": d.project_id, "contact_id": d.contact_id,
        "created_at": d.created_at.isoformat() if d.created_at else None,
    }


@router.get("/inbox")
async def api_list_inbox(
    request: Request,
    user: User = Depends(require_user),
    status: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    only_important: bool = Query(False),
    limit: int = Query(50, le=200),
):
    async with AsyncSessionLocal() as s:
        items = await _list_inbox(s, user, status=status, category=category,
                                  only_important=only_important, limit=limit)
        return {"items": [_inbox_dto(i) for i in items]}


@router.post("/inbox/{item_id}/processed")
async def api_inbox_mark_processed(
    item_id: int, user: User = Depends(require_user),
):
    async with AsyncSessionLocal() as s:
        item = await _get_inbox_item(s, user, item_id)
        if not item:
            raise HTTPException(404, "not found")
        await _mark_inbox_processed(s, item)
        return {"ok": True, "item": _inbox_dto(item)}


@router.get("/actions")
async def api_list_actions(
    user: User = Depends(require_user), limit: int = Query(50, le=200),
):
    async with AsyncSessionLocal() as s:
        actions = await _list_pending_actions(s, user, limit=limit)
        return {"items": [_action_dto(a) for a in actions]}


@router.post("/actions/{action_id}/approve")
async def api_approve_action(
    action_id: int, user: User = Depends(require_user),
):
    async with AsyncSessionLocal() as s:
        a = await _get_action(s, user, action_id)
        if not a:
            raise HTTPException(404, "not found")
        a = await _approve_action(s, a)
        a = await _execute_action(s, user, a)
        return {"ok": True, "action": _action_dto(a)}


@router.post("/actions/{action_id}/reject")
async def api_reject_action(
    action_id: int, user: User = Depends(require_user),
):
    async with AsyncSessionLocal() as s:
        a = await _get_action(s, user, action_id)
        if not a:
            raise HTTPException(404, "not found")
        a = await _reject_action(s, a)
        return {"ok": True, "action": _action_dto(a)}


@router.get("/projects")
async def api_list_projects(
    user: User = Depends(require_user),
    include_archived: bool = Query(False),
):
    async with AsyncSessionLocal() as s:
        projects = await _list_projects(s, user, include_archived=include_archived)
        return {"items": [_project_dto(p) for p in projects]}


@router.post("/projects")
async def api_create_project(
    body: dict = Body(...), user: User = Depends(require_user),
):
    name = (body.get("name") or "").strip()
    if not name:
        raise HTTPException(400, "name is required")
    async with AsyncSessionLocal() as s:
        p = await _create_project(
            s, user, name=name,
            description=body.get("description"),
            aliases=body.get("aliases") or [],
            tags=body.get("tags") or [],
            priority=body.get("priority") or "medium",
        )
        return {"ok": True, "project": _project_dto(p)}


@router.get("/projects/{project_id}/brief")
async def api_project_brief(
    project_id: int, user: User = Depends(require_user),
):
    async with AsyncSessionLocal() as s:
        from database.models import Project as _P
        p = (await s.execute(
            select(_P).where(_P.id == project_id, _P.user_id == user.id)
        )).scalar_one_or_none()
        if not p:
            raise HTTPException(404, "project not found")
        return await _build_project_brief(s, user, p)


@router.get("/contacts")
async def api_list_contacts(
    user: User = Depends(require_user), limit: int = Query(100, le=500),
):
    async with AsyncSessionLocal() as s:
        contacts = await _list_contacts(s, user, limit=limit)
        return {"items": [_contact_dto(c) for c in contacts]}


@router.get("/documents")
async def api_list_documents(
    user: User = Depends(require_user),
    project_id: Optional[int] = Query(None),
    limit: int = Query(50, le=200),
):
    async with AsyncSessionLocal() as s:
        docs = await _list_documents(s, user, project_id=project_id, limit=limit)
        return {"items": [_doc_dto(d) for d in docs]}


@router.get("/brief/daily")
async def api_daily_brief(user: User = Depends(require_user)):
    async with AsyncSessionLocal() as s:
        brief = await _build_daily_brief(s, user)
        return brief.model_dump(mode="json")


# ─── Dossier ─────────────────────────────────────────────────────────────────
from services.dossier_service import (
    archive_dossier as _archive_dossier,
    find_dossier_by_name as _find_dossier_by_name,
    get_dossier as _get_dossier,
    get_dossier_brief as _get_dossier_brief,
    list_dossiers as _list_dossiers,
    refresh_dossier_internal as _refresh_dossier_internal,
    update_monitoring_level as _update_monitoring_level,
)


def _dossier_dto(d):
    return {
        "id": d.id,
        "person_name": d.person_name,
        "company_name": d.company_name,
        "contact_id": d.contact_id,
        "dossier_type": d.dossier_type,
        "importance_level": d.importance_level,
        "monitoring_level": d.monitoring_level,
        "status": d.status,
        "executive_summary": d.executive_summary,
        "recommended_next_action": d.recommended_next_action,
        "last_internal_refresh_at": (
            d.last_internal_refresh_at.isoformat()
            if d.last_internal_refresh_at else None
        ),
    }


@router.get("/dossiers")
async def api_list_dossiers(
    user: User = Depends(require_user),
    include_archived: bool = Query(False),
    limit: int = Query(100, le=500),
):
    async with AsyncSessionLocal() as s:
        items = await _list_dossiers(
            s, user, include_archived=include_archived, limit=limit,
        )
        return {"items": [_dossier_dto(d) for d in items]}


@router.get("/dossiers/search")
async def api_search_dossier(
    q: str = Query(..., min_length=1, max_length=200),
    user: User = Depends(require_user),
):
    async with AsyncSessionLocal() as s:
        d = await _find_dossier_by_name(s, user, q)
        if d is None:
            raise HTTPException(404, "dossier not found")
        return _dossier_dto(d)


@router.get("/dossiers/{dossier_id}")
async def api_get_dossier(
    dossier_id: int, user: User = Depends(require_user),
):
    async with AsyncSessionLocal() as s:
        d = await _get_dossier(s, user, dossier_id)
        if d is None:
            raise HTTPException(404, "dossier not found")
        return await _get_dossier_brief(s, user, d)


@router.post("/dossiers/{dossier_id}/refresh")
async def api_refresh_dossier(
    dossier_id: int, user: User = Depends(require_user),
):
    async with AsyncSessionLocal() as s:
        d = await _get_dossier(s, user, dossier_id)
        if d is None:
            raise HTTPException(404, "dossier not found")
        await _refresh_dossier_internal(s, user, d)
        return {"ok": True, "brief": await _get_dossier_brief(s, user, d)}


@router.patch("/dossiers/{dossier_id}")
async def api_update_dossier(
    dossier_id: int,
    body: dict = Body(...),
    user: User = Depends(require_user),
):
    async with AsyncSessionLocal() as s:
        d = await _get_dossier(s, user, dossier_id)
        if d is None:
            raise HTTPException(404, "dossier not found")
        if "monitoring_level" in body:
            try:
                await _update_monitoring_level(s, d, body["monitoring_level"])
            except ValueError as e:
                raise HTTPException(400, str(e))
        if body.get("archive") is True:
            await _archive_dossier(s, d)
        return {"ok": True, "dossier": _dossier_dto(d)}
