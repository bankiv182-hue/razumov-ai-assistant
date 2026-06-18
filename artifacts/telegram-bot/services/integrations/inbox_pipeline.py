"""End-to-end pipeline: fetch from external sources → store → AI analyze → suggestions."""
import asyncio
import json
import logging
from datetime import datetime
from typing import Dict, List
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

# Per-account locks prevent concurrent sync (scheduler + manual trigger)
_account_locks: "Dict[int, asyncio.Lock]" = {}

def _lock_for(account_id: int) -> asyncio.Lock:
    lock = _account_locks.get(account_id)
    if lock is None:
        lock = asyncio.Lock()
        _account_locks[account_id] = lock
    return lock

from database import AsyncSessionLocal
from database.models import (
    IntegrationAccount, ExternalMessage, User, Task,
    PROVIDER_GMAIL, PROVIDER_YANDEX, PROVIDER_GCAL,
    SUGG_SUGGESTED, SUGG_NEEDS_CONFIRM, SUGG_REJECTED, SUGG_CREATED,
    RULE_IGNORED, RULE_IMPORTANT, RULE_ALWAYS_TASK,
    TRIAGE_IMPORTANT_TASK, TRIAGE_AI_HANDLE, TRIAGE_IGNORE,
)
from services.crypto import decrypt_json, encrypt_json
from services.sender_rules_service import lookup as lookup_rule
from services.suggestion_service import create_suggestion
from services.task_service import create_task
from services.ai_service import (
    analyze_email_for_actions, analyze_event_for_prep,
)
from services.email_triage import triage_email, decide_routing, EmailTriageResult
from .normalized import NormalizedItem
from .gmail import GmailSource
from .yandex import YandexSource
from .gcalendar import GoogleCalendarSource

logger = logging.getLogger(__name__)

SOURCE_MAP = {
    PROVIDER_GMAIL: GmailSource,
    PROVIDER_YANDEX: YandexSource,
    PROVIDER_GCAL: GoogleCalendarSource,
}


async def _persist_message(session: AsyncSession, user: User, account: IntegrationAccount, item: NormalizedItem) -> ExternalMessage:
    """Insert if not exists, return persisted ExternalMessage."""
    res = await session.execute(
        select(ExternalMessage).where(
            ExternalMessage.integration_account_id == account.id,
            ExternalMessage.external_id == item.external_id,
        )
    )
    existing = res.scalar_one_or_none()
    if existing:
        return existing
    # Persist headers + attachments inside raw_metadata so the triage
    # pipeline can re-hydrate them later without a schema change.
    raw_meta = dict(item.raw_metadata or {})
    if item.headers:
        raw_meta["headers"] = item.headers
    if item.attachments:
        raw_meta["attachments"] = item.attachments
    if item.to:
        raw_meta["to"] = item.to
    em = ExternalMessage(
        user_id=user.id,
        integration_account_id=account.id,
        source=item.source,
        external_id=item.external_id,
        thread_id=item.thread_id,
        kind=item.kind,
        sender_email=item.sender_email,
        sender_name=item.sender_name,
        subject_or_title=item.subject_or_title,
        snippet=item.snippet,
        body_text=item.body_text,
        received_at=item.received_at,
        starts_at=item.starts_at,
        ends_at=item.ends_at,
        participants_json=json.dumps(item.participants, ensure_ascii=False) if item.participants else None,
        labels_json=json.dumps(item.labels, ensure_ascii=False) if item.labels else None,
        raw_metadata_json=json.dumps(raw_meta, ensure_ascii=False, default=str) if raw_meta else None,
    )
    session.add(em)
    try:
        await session.commit()
        await session.refresh(em)
    except IntegrityError:
        await session.rollback()
        res = await session.execute(
            select(ExternalMessage).where(
                ExternalMessage.integration_account_id == account.id,
                ExternalMessage.external_id == item.external_id,
            )
        )
        em = res.scalar_one()
    return em


def _email_payload_from_triage(em: ExternalMessage, t: EmailTriageResult) -> dict:
    """Build the suggestion/task payload from a validated triage result."""
    title = (t.suggested_task_title or em.subject_or_title or "Письмо").strip()
    desc_lines = []
    if t.short_summary:
        desc_lines.append(t.short_summary)
    if t.suggested_task_description:
        desc_lines.append(t.suggested_task_description)
    desc_lines.append("")
    desc_lines.append(f"Отправитель: {em.sender_name or ''} <{em.sender_email or ''}>")
    desc_lines.append(f"Тема: {em.subject_or_title or '—'}")
    if em.received_at:
        desc_lines.append(f"Дата: {em.received_at.strftime('%Y-%m-%d %H:%M')}")
    if em.raw_metadata_json:
        try:
            atts = (json.loads(em.raw_metadata_json) or {}).get("attachments") or []
            if atts:
                names = ", ".join(a.get("filename", "?") for a in atts[:6])
                desc_lines.append(f"Вложения: {names}")
        except Exception:
            pass
    if t.reasoning_short:
        desc_lines.append(f"Почему важно: {t.reasoning_short}")
    return {
        "title": title[:500],
        "description": "\n".join(desc_lines).strip(),
        "category": "Письма",
        "priority": t.suggested_priority,
        "deadline": t.suggested_deadline_iso,
        "labels": t.suggested_labels,
    }


async def _create_task_from_triage(
    session: AsyncSession, user: User, em: ExternalMessage, t: EmailTriageResult,
) -> Task:
    """Create a real Task + a SUGG_CREATED audit suggestion. Idempotent.

    Idempotency: if `em.task_created_id` is already set, return the existing
    task without creating a duplicate.
    """
    # Re-read the row to defeat races where another worker just set
    # task_created_id concurrently. Within one process the per-account
    # asyncio.Lock already serializes; this guard adds a second line of
    # defence for the multi-process case.
    from sqlalchemy import select as _sel
    fresh = await session.execute(_sel(ExternalMessage).where(ExternalMessage.id == em.id))
    em = fresh.scalar_one()
    if em.task_created_id:
        res = await session.execute(_sel(Task).where(Task.id == em.task_created_id))
        existing = res.scalar_one_or_none()
        if existing:
            return existing

    payload = _email_payload_from_triage(em, t)
    deadline_dt = None
    if payload.get("deadline"):
        try:
            deadline_dt = datetime.fromisoformat(str(payload["deadline"]).replace("Z", "+00:00"))
            if deadline_dt.tzinfo is not None:
                deadline_dt = deadline_dt.replace(tzinfo=None)
        except Exception:
            deadline_dt = None

    task = await create_task(
        session, user,
        title=payload["title"],
        description=payload["description"],
        category=payload["category"],
        priority=payload["priority"],
        deadline=deadline_dt,
    )
    em.task_created_id = task.id
    # Keep an audit suggestion (SUGG_CREATED) so the dashboard still shows
    # the provenance + confidence of the auto-created task.
    s = await create_suggestion(
        session, user,
        title=payload["title"],
        summary=t.short_summary or em.snippet or "",
        ai_reason=t.reasoning_short or "",
        suggestion_type="task",
        source_badge=em.source,
        sender_email=em.sender_email,
        payload=payload,
        confidence=t.confidence,
        external_message_id=em.id,
        initial_status=SUGG_CREATED,
    )
    s.created_task_id = task.id
    s.confirmed_at = datetime.utcnow()
    await session.commit()
    return task


async def analyze_and_suggest(
    session: AsyncSession, user: User, em: ExternalMessage,
    *, item: "NormalizedItem | None" = None,
):
    """Process a stored message: triage emails, classic actions for events.

    Honors sender rules. Idempotent — `em.ai_processed` guards against
    repeat work even if the same message is delivered twice.
    """
    if em.ai_processed:
        return None

    rule = await lookup_rule(session, user, em.sender_email or "")

    # ── Calendar events still use the classic prep flow ─────────────────
    if em.kind != "email":
        if rule == RULE_IGNORED:
            em.ai_processed = True
            em.process_status = "processed"
            await session.commit()
            return None
        try:
            ai = await analyze_event_for_prep(
                title=em.subject_or_title or "",
                description=em.body_text or "",
                starts_at=em.starts_at.isoformat() if em.starts_at else None,
                participants=json.loads(em.participants_json) if em.participants_json else [],
            )
        except Exception as e:
            logger.warning(f"AI event analyze failed for em={em.id}: {e}")
            em.ai_processed = True
            em.process_status = "failed"
            em.last_process_error = str(e)[:500]
            await session.commit()
            return None
        em.ai_processed = True
        em.process_status = "processed"
        await session.commit()
        if not ai or not ai.get("actionable"):
            return None
        confidence = float(ai.get("confidence", 0.5))
        status = SUGG_NEEDS_CONFIRM if confidence >= 0.55 or rule == RULE_IMPORTANT else SUGG_SUGGESTED
        payload = {
            "title": ai.get("title") or em.subject_or_title,
            "description": ai.get("description"),
            "category": ai.get("category") or "Встречи",
            "priority": ai.get("priority") or "medium",
            "deadline": ai.get("deadline"),
        }
        return await create_suggestion(
            session, user,
            title=payload["title"] or "Действие",
            summary=ai.get("summary") or em.snippet or "",
            ai_reason=ai.get("reason") or "",
            suggestion_type=ai.get("suggestion_type") or "prep_task",
            source_badge=em.source,
            sender_email=em.sender_email,
            payload=payload,
            confidence=confidence,
            external_message_id=em.id,
            initial_status=status,
        )

    # ── Email triage path ───────────────────────────────────────────────
    headers = {}
    attachments = []
    to_field = ""
    if em.raw_metadata_json:
        try:
            meta = json.loads(em.raw_metadata_json) or {}
            headers = meta.get("headers") or {}
            attachments = meta.get("attachments") or []
            to_field = meta.get("to") or ""
        except Exception:
            pass
    # Prefer fresh NormalizedItem when sync is in flight (richer data).
    if item is not None:
        headers = item.headers or headers
        attachments = item.attachments or attachments
        to_field = item.to or to_field

    try:
        triage = await triage_email(
            sender_email=em.sender_email or "",
            sender_name=em.sender_name or "",
            to=to_field,
            subject=em.subject_or_title or "",
            body=em.body_text or em.snippet or "",
            headers=headers,
            attachments=attachments,
            sender_rule=rule,
        )
    except Exception as e:
        # Log only the kind of error, never the body.
        logger.warning("triage_email failed em=%s: %s", em.id, type(e).__name__)
        em.ai_processed = True
        em.process_status = "failed"
        em.last_process_error = type(e).__name__
        await session.commit()
        return None

    # Persist triage verdict on the ExternalMessage row for audit + UI.
    em.triage_category = triage.category
    em.triage_confidence = triage.confidence
    em.triage_importance = triage.importance_score
    em.triage_summary = (triage.short_summary or "")[:1000]
    em.triage_reasoning = (triage.reasoning_short or "")[:1000]
    em.triage_action = triage.suggested_ai_action
    em.ai_processed = True
    em.process_status = "processed"
    await session.commit()

    # Auto-create a task from email ONLY when the sender is in the user's
    # important list (RULE_IMPORTANT) or has an explicit always-task rule.
    # Everything else routes to a suggestion the user must confirm — AI
    # confidence alone never creates a task silently.
    routing = decide_routing(
        triage,
        sender_is_important=(rule in (RULE_IMPORTANT, RULE_ALWAYS_TASK)),
    )
    action = routing["action"]

    if action == "create_task":
        task = await _create_task_from_triage(session, user, em, triage)
        logger.info(
            "triage[%s]: auto-created task #%s (conf=%.2f, importance=%d)",
            em.source, task.id, triage.confidence, triage.importance_score,
        )
        # Return the audit suggestion so callers (and notify_inbox_suggestions)
        # can pick it up. Look it up by external_message_id.
        from sqlalchemy import select as _sel
        from database.models import AISuggestion as _AS
        res = await session.execute(
            _sel(_AS).where(_AS.external_message_id == em.id, _AS.status == SUGG_CREATED)
            .order_by(_AS.id.desc()).limit(1)
        )
        return res.scalar_one_or_none()

    if action == "suggest":
        payload = _email_payload_from_triage(em, triage)
        return await create_suggestion(
            session, user,
            title=payload["title"],
            summary=triage.short_summary or em.snippet or "",
            ai_reason=triage.reasoning_short or "",
            suggestion_type="task",
            source_badge=em.source,
            sender_email=em.sender_email,
            payload=payload,
            confidence=triage.confidence,
            external_message_id=em.id,
            initial_status=SUGG_NEEDS_CONFIRM,
        )

    if action == "ai_handle":
        # Park as a low-priority suggestion. Notification is gated by routing.
        payload = _email_payload_from_triage(em, triage)
        initial = SUGG_NEEDS_CONFIRM if routing["notify"] else SUGG_SUGGESTED
        return await create_suggestion(
            session, user,
            title=payload["title"],
            summary=triage.short_summary or em.snippet or "",
            ai_reason=triage.reasoning_short or "ИИ обработал тихо.",
            suggestion_type="ai_summary",
            source_badge=em.source,
            sender_email=em.sender_email,
            payload=payload,
            confidence=triage.confidence,
            external_message_id=em.id,
            initial_status=initial,
        )

    # action == "ignore" → silent
    return None


async def sync_account(account_id: int, max_results: int = 15) -> int:
    """Fetch + analyze a single integration account. Returns # new messages processed.
    Concurrency-safe: per-account asyncio.Lock prevents duplicate processing.
    Transient fetch errors are logged but do NOT permanently disable the account.
    """
    async with _lock_for(account_id):
      async with AsyncSessionLocal() as session:
        res = await session.execute(select(IntegrationAccount).where(IntegrationAccount.id == account_id))
        account = res.scalar_one_or_none()
        if not account or account.status not in ("active", "error"):
            return 0
        user_res = await session.execute(select(User).where(User.id == account.user_id))
        user = user_res.scalar_one()

        try:
            creds = decrypt_json(account.credentials_enc)
        except Exception as e:
            # Decryption failure IS permanent (wrong key / tampered) — disable.
            account.status = "error"
            account.last_error = f"Не удалось расшифровать креды: {e}"
            await session.commit()
            return 0

        SrcCls = SOURCE_MAP.get(account.provider)
        if not SrcCls:
            return 0

        try:
            items: List[NormalizedItem] = await SrcCls.fetch_recent(creds, max_results=max_results)
        except Exception as e:
            # Distinguish auth errors (permanent) from transient (network/5xx).
            msg = str(e).lower()
            is_auth = any(k in msg for k in ("unauthorized", "401", "403", "invalid_grant", "authenticationfailed", "login failed"))
            account.last_error = str(e)[:500]
            if is_auth:
                account.status = "error"
                logger.warning(f"AUTH error account {account.id} ({account.provider}): {e}")
            else:
                # Stay active so next scheduled run retries automatically.
                logger.info(f"Transient fetch error account {account.id}: {e}")
            await session.commit()
            return 0

        # Persist updated tokens (Google may have refreshed access_token)
        try:
            account.credentials_enc = encrypt_json(creds)
        except Exception:
            pass

        new_count = 0
        for item in items:
            em = await _persist_message(session, user, account, item)
            if not em.ai_processed:
                await analyze_and_suggest(session, user, em, item=item)
                new_count += 1
            # Mirror to UnifiedInbox + classify attachments. Defensive — never
            # let the operational-HQ layer break the legacy ingestion pipeline.
            try:
                from services.operational_hq import mirror_email_to_hq
                await mirror_email_to_hq(session, user, em, item=item)
            except Exception as e:
                logger.warning("op-HQ mirror failed em=%s: %s", em.id, type(e).__name__)

        account.last_sync_at = datetime.utcnow()
        account.status = "active"
        account.last_error = None
        await session.commit()
        return new_count


async def sync_all_users() -> int:
    """Sync all active integration accounts."""
    async with AsyncSessionLocal() as session:
        res = await session.execute(select(IntegrationAccount).where(IntegrationAccount.status == "active"))
        accounts = res.scalars().all()
    total = 0
    for acc in accounts:
        try:
            total += await sync_account(acc.id)
        except Exception as e:
            logger.warning(f"sync_all_users: account {acc.id} failed: {e}")
    return total
