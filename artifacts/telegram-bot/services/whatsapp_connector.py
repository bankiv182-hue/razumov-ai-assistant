"""WhatsApp Business webhook connector.

Receives webhook payloads from Meta WhatsApp Cloud API:
https://developers.facebook.com/docs/whatsapp/cloud-api/webhooks/payload-examples

Pipeline:
1.  POST body → SHA256-deduped + HMAC-validated (X-Hub-Signature-256).
2.  Raw payload row stored in `whatsapp_webhook_events` for audit.
3.  Routed to a tenant via `IntegrationAccount(provider="whatsapp",
    account_email=phone_number_id)`.  Falls back to env / single-tenant if
    no account is registered yet.
4.  Each text message becomes a `WhatsAppMessage` row.
5.  AI analyzer + sender rules → `AISuggestion` (needs_confirmation / parked).
6.  Status updates (sent/delivered/read/failed) are reflected on the
    matching `WhatsAppMessage` row.

NB: Configuration (env):
    WHATSAPP_VERIFY_TOKEN   – the string you pasted into Meta dashboard.
    WHATSAPP_APP_SECRET     – Meta app secret used for X-Hub-Signature-256.
    WHATSAPP_ACCESS_TOKEN   – default Cloud-API bearer for outbound sends.
    WHATSAPP_PHONE_NUMBER_ID – default business phone number id.
    WHATSAPP_DEFAULT_USER_TELEGRAM_ID – fallback user when a webhook arrives
                                        before any IntegrationAccount exists.
"""
import os
import json
import hmac
import hashlib
import logging
from datetime import datetime
from typing import Dict, Any, List, Optional, Tuple

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from database import AsyncSessionLocal
from database.models import (
    WhatsAppMessage, WhatsAppWebhookEvent, IntegrationAccount, User,
    SUGG_NEEDS_CONFIRM, SUGG_SUGGESTED, RULE_IGNORED, RULE_IMPORTANT,
    VIS_PRIVATE,
)
from services.ai_service import analyze_email_for_actions
from services.suggestion_service import create_suggestion
from services.sender_rules_service import lookup as lookup_rule

logger = logging.getLogger(__name__)

# ── Compatibility re-exports (the rest of the codebase imports these names) ──
VERIFY_TOKEN = os.environ.get("WHATSAPP_VERIFY_TOKEN", "")
APP_SECRET = os.environ.get("WHATSAPP_APP_SECRET", "")
PROVIDER_WHATSAPP = "whatsapp"

def _truthy(v: Optional[str]) -> bool:
    return (v or "").strip().lower() in ("1", "true", "yes", "on")

# Fail-open ONLY when explicitly opted in (local dev). In production the
# default is fail-closed when APP_SECRET is missing.
DEV_ALLOW_UNSIGNED = _truthy(os.environ.get("WHATSAPP_DEV_ALLOW_UNSIGNED"))
# Multi-tenant fallback (default-user / first-user) is opt-in for single-tenant
# installs — disabled by default to prevent cross-tenant data exposure.
SINGLE_TENANT_FALLBACK = _truthy(os.environ.get("WHATSAPP_SINGLE_TENANT_FALLBACK"))


# ─── Signature / dedup ────────────────────────────────────────────────────────

def verify_signature(raw_body: bytes, signature_header: Optional[str]) -> bool:
    """Validate Meta's X-Hub-Signature-256: 'sha256=<hex>'.

    If APP_SECRET is unset (dev mode), returns True so local testing works
    without a real Meta app — but a warning is logged each time so it can
    never go unnoticed in production logs.
    """
    if not APP_SECRET:
        if DEV_ALLOW_UNSIGNED:
            logger.warning("WHATSAPP_APP_SECRET unset — accepting webhook (DEV_ALLOW_UNSIGNED)")
            return True
        logger.error("WHATSAPP_APP_SECRET is not set — rejecting webhook (set WHATSAPP_DEV_ALLOW_UNSIGNED=1 for local dev)")
        return False
    if not signature_header or not signature_header.startswith("sha256="):
        return False
    expected = hmac.new(APP_SECRET.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    provided = signature_header.split("=", 1)[1].strip()
    return hmac.compare_digest(expected, provided)


def _payload_hash(raw_body: bytes) -> str:
    return hashlib.sha256(raw_body).hexdigest()


def _classify_event(payload: Dict[str, Any]) -> Tuple[str, Optional[str]]:
    """Return (event_type, phone_number_id) based on payload shape."""
    try:
        for entry in payload.get("entry", []) or []:
            for change in entry.get("changes", []) or []:
                value = change.get("value", {}) or {}
                pnid = (value.get("metadata") or {}).get("phone_number_id")
                if value.get("messages"):
                    return "message", pnid
                if value.get("statuses"):
                    return "status", pnid
    except Exception:
        pass
    return "unknown", None


# ─── Normalization ────────────────────────────────────────────────────────────

def _extract_media(msg: Dict[str, Any]) -> Tuple[Optional[str], Optional[str], str]:
    """Returns (media_url, media_mime, fallback_text_for_non_text)."""
    mtype = msg.get("type", "text")
    if mtype == "text":
        return None, None, ((msg.get("text") or {}).get("body") or "").strip()
    sub = msg.get(mtype) or {}
    media_url = sub.get("link") or sub.get("id")  # Cloud API gives `id`, not URL
    media_mime = sub.get("mime_type")
    caption = sub.get("caption") or ""
    label = {
        "image": "[Изображение]", "audio": "[Голосовое]", "video": "[Видео]",
        "document": "[Документ]", "sticker": "[Стикер]",
        "location": "[Локация]", "contacts": "[Контакт]",
        "interactive": "[Интерактивное сообщение]",
        "button": "[Кнопка]",
    }.get(mtype, f"[{mtype}]")
    return media_url, media_mime, (f"{label} {caption}".strip())


def normalize_payload(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Convert Meta WhatsApp webhook payload into list of unified messages."""
    out: List[Dict[str, Any]] = []
    try:
        for entry in payload.get("entry", []) or []:
            for change in entry.get("changes", []) or []:
                value = change.get("value", {}) or {}
                pnid = (value.get("metadata") or {}).get("phone_number_id")
                contacts = {c.get("wa_id"): c for c in (value.get("contacts") or [])}
                for msg in value.get("messages", []) or []:
                    wa_id = msg.get("from", "")
                    contact = contacts.get(wa_id, {})
                    sender_name = (contact.get("profile") or {}).get("name") or wa_id
                    ts = msg.get("timestamp")
                    received_at = None
                    if ts:
                        try:
                            received_at = datetime.utcfromtimestamp(int(ts))
                        except Exception:
                            pass
                    media_url, media_mime, text_body = _extract_media(msg)
                    out.append({
                        "source": "whatsapp_business",
                        "external_id": msg.get("id") or f"{wa_id}-{ts}",
                        "phone_number_id": pnid,
                        "sender_phone": wa_id,
                        "sender_name": sender_name,
                        "sender_display": f"{sender_name} ({wa_id})" if sender_name and sender_name != wa_id else wa_id,
                        "wa_message_type": msg.get("type", "text"),
                        "media_url": media_url,
                        "media_mime": media_mime,
                        "text": text_body,
                        "received_at": received_at or datetime.utcnow(),
                        "raw_metadata": {"wa_id": wa_id, "phone_number_id": pnid, "type": msg.get("type")},
                    })
    except Exception as e:
        logger.warning(f"WhatsApp normalize failed: {e}")
    return out


def normalize_statuses(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    try:
        for entry in payload.get("entry", []) or []:
            for change in entry.get("changes", []) or []:
                value = change.get("value", {}) or {}
                for st in value.get("statuses", []) or []:
                    err = (st.get("errors") or [{}])[0] if st.get("errors") else {}
                    out.append({
                        "external_id": st.get("id"),
                        "status": st.get("status"),
                        "phone_number_id": (value.get("metadata") or {}).get("phone_number_id"),
                        "error_text": err.get("title") or err.get("message"),
                    })
    except Exception as e:
        logger.warning(f"WhatsApp normalize_statuses failed: {e}")
    return out


# ─── Tenant resolution ────────────────────────────────────────────────────────

async def _resolve_user_for_phone(session: AsyncSession, phone_number_id: Optional[str]) -> Tuple[Optional[User], Optional[IntegrationAccount]]:
    """Look up the User/IntegrationAccount that owns this WhatsApp number.

    Strategy:
    1. IntegrationAccount(provider='whatsapp', account_email=phone_number_id).
    2. WHATSAPP_DEFAULT_USER_TELEGRAM_ID env override.
    3. First user in DB (single-tenant install).
    """
    if phone_number_id:
        res = await session.execute(
            select(IntegrationAccount).where(
                IntegrationAccount.provider == PROVIDER_WHATSAPP,
                IntegrationAccount.account_email == phone_number_id,
            )
        )
        acc = res.scalar_one_or_none()
        if acc:
            ures = await session.execute(select(User).where(User.id == acc.user_id))
            u = ures.scalar_one_or_none()
            if u:
                return u, acc

    # Fallbacks are intentionally opt-in to avoid cross-tenant misrouting.
    if not SINGLE_TENANT_FALLBACK:
        return None, None

    tid_raw = os.environ.get("WHATSAPP_DEFAULT_USER_TELEGRAM_ID")
    if tid_raw:
        try:
            tid = int(tid_raw)
            res = await session.execute(select(User).where(User.telegram_id == tid))
            u = res.scalar_one_or_none()
            if u:
                return u, None
        except Exception:
            pass

    res = await session.execute(select(User).order_by(User.id.asc()).limit(1))
    return res.scalar_one_or_none(), None


# ─── Persistence + analysis ───────────────────────────────────────────────────

async def _store_and_analyze(
    session: AsyncSession,
    user: User,
    account: Optional[IntegrationAccount],
    item: Dict[str, Any],
) -> Optional[WhatsAppMessage]:
    """Insert if new, then run AI → AISuggestion. Returns the WhatsAppMessage."""
    res = await session.execute(
        select(WhatsAppMessage).where(
            WhatsAppMessage.user_id == user.id,
            WhatsAppMessage.external_id == item["external_id"],
        )
    )
    existing = res.scalar_one_or_none()
    if existing:
        return existing

    sender_display = item.get("sender_display") or item.get("sender_name") or item.get("sender_phone")
    wa = WhatsAppMessage(
        user_id=user.id,
        workspace_id=(account.workspace_id if account else None),
        visibility=VIS_PRIVATE,
        external_id=item["external_id"],
        sender=sender_display,
        text=item.get("text"),
        received_at=item.get("received_at"),
        metadata_json=json.dumps(item.get("raw_metadata") or {}, ensure_ascii=False),
        integration_account_id=(account.id if account else None),
        phone_number_id=item.get("phone_number_id"),
        sender_phone=item.get("sender_phone"),
        sender_name=item.get("sender_name"),
        wa_message_type=item.get("wa_message_type") or "text",
        media_url=item.get("media_url"),
        media_mime=item.get("media_mime"),
        is_outbound=False,
    )
    session.add(wa)
    try:
        await session.commit()
        await session.refresh(wa)
    except IntegrityError:
        await session.rollback()
        res = await session.execute(
            select(WhatsAppMessage).where(
                WhatsAppMessage.user_id == user.id,
                WhatsAppMessage.external_id == item["external_id"],
            )
        )
        wa = res.scalar_one()
        if wa.ai_processed:
            return wa

    # Sender rule: use phone (preferred) or display string
    sender_key = (item.get("sender_phone") or wa.sender or "").lower()
    rule = await lookup_rule(session, user, sender_key)
    if rule == RULE_IGNORED:
        wa.ai_processed = True
        await session.commit()
        return wa

    # Skip AI for non-text payloads — store, but don't generate suggestion.
    if (wa.wa_message_type or "text") != "text" or not (wa.text or "").strip():
        wa.ai_processed = True
        await session.commit()
        return wa

    try:
        ai = await analyze_email_for_actions(
            sender=wa.sender or "WhatsApp",
            subject="WhatsApp сообщение",
            body=wa.text or "",
        )
    except Exception as e:
        logger.warning(f"WA AI analyze failed for wa={wa.id}: {e}")
        wa.ai_processed = True
        await session.commit()
        return wa

    wa.ai_processed = True
    await session.commit()

    if not ai or not ai.get("actionable"):
        return wa

    confidence = float(ai.get("confidence", 0.5))
    if rule == RULE_IMPORTANT or confidence >= 0.55:
        status = SUGG_NEEDS_CONFIRM
    else:
        status = SUGG_SUGGESTED

    payload = {
        "title": ai.get("title") or (wa.text or "")[:80],
        "description": ai.get("description") or wa.text,
        "category": ai.get("category") or "WhatsApp",
        "priority": ai.get("priority") or ("high" if rule == RULE_IMPORTANT else "medium"),
        "deadline": ai.get("deadline"),
    }
    sugg = await create_suggestion(
        session, user,
        title=payload["title"] or "Действие",
        summary=ai.get("summary") or (wa.text or "")[:300],
        ai_reason=ai.get("reason") or "",
        suggestion_type=ai.get("suggestion_type") or "task",
        source_badge="whatsapp",
        sender_email=sender_key or None,
        payload=payload,
        confidence=confidence,
        external_message_id=None,
        initial_status=status,
    )
    try:
        wa.suggestion_id = sugg.id
        await session.commit()
    except Exception:
        await session.rollback()

    # Important sender → fire immediate Telegram notification (best-effort).
    if rule == RULE_IMPORTANT:
        try:
            from services.reminder_service import notify_user_text
            from utils.html import h as _h
            await notify_user_text(
                user.telegram_id,
                f"⭐ <b>WhatsApp от важного контакта</b>\n"
                f"<b>{_h(wa.sender or '')}</b>\n\n"
                f"{_h((wa.text or '')[:500])}\n\n"
                f"AI: {_h(payload['title'] or '')}",
            )
        except Exception:
            pass

    # Mirror to UnifiedInbox (defensive — must never break WA ingestion).
    try:
        from services.operational_hq import mirror_whatsapp_to_hq
        await mirror_whatsapp_to_hq(session, user, wa)
    except Exception as e:
        logger.warning("op-HQ WA mirror failed wa=%s: %s", wa.id, type(e).__name__)

    return wa


async def _apply_status_update(session: AsyncSession, st: Dict[str, Any]) -> bool:
    """Patch delivery_status. Scoped by external_id + phone_number_id to
    avoid cross-tenant updates if Meta ever reuses an id namespace."""
    ext_id = st.get("external_id")
    if not ext_id:
        return False
    pnid = st.get("phone_number_id")
    q = select(WhatsAppMessage).where(WhatsAppMessage.external_id == ext_id)
    if pnid:
        q = q.where(WhatsAppMessage.phone_number_id == pnid)
    res = await session.execute(q.limit(1))
    wa = res.scalar_one_or_none()
    if not wa:
        return False
    wa.delivery_status = st.get("status")
    if st.get("error_text"):
        wa.error_text = st.get("error_text")
    await session.commit()
    return True


# ─── Top-level entry points ───────────────────────────────────────────────────

async def handle_webhook(payload: Dict[str, Any]) -> Dict[str, int]:
    """Legacy entry-point used by the existing API. Kept for back-compat.

    New API path goes through `process_event(raw_body, signature)` which also
    enforces signature verification + dedup.
    """
    msgs = normalize_payload(payload)
    statuses = normalize_statuses(payload)
    stored = 0
    status_applied = 0
    async with AsyncSessionLocal() as session:
        # Group messages by phone_number_id for tenant resolution.
        for item in msgs:
            user, account = await _resolve_user_for_phone(session, item.get("phone_number_id"))
            if not user:
                logger.warning("WhatsApp: no user for phone_number_id=%s, dropping", item.get("phone_number_id"))
                continue
            try:
                wa = await _store_and_analyze(session, user, account, item)
                if wa:
                    stored += 1
            except Exception as e:
                logger.warning(f"WA handle item failed: {e}")
        for st in statuses:
            try:
                if await _apply_status_update(session, st):
                    status_applied += 1
            except Exception as e:
                logger.warning(f"WA status update failed: {e}")
    return {"received": len(msgs), "stored": stored, "statuses": status_applied}


async def process_event(raw_body: bytes, signature_header: Optional[str]) -> Dict[str, Any]:
    """Primary entry-point. Verifies signature, dedups, persists raw event, processes.

    Returns dict with keys:
      ok, signature_valid, duplicate, event_type, received, stored, statuses
    """
    sig_ok = verify_signature(raw_body, signature_header)
    digest = _payload_hash(raw_body)

    # Reject before touching the audit table so failed-signature attempts
    # cannot block a future legitimate retry of the same payload.
    if not sig_ok:
        return {"ok": False, "signature_valid": False, "duplicate": False,
                "event_type": "unknown", "received": 0, "stored": 0, "statuses": 0,
                "error": "invalid signature"}

    try:
        payload = json.loads(raw_body.decode("utf-8") or "{}")
    except Exception:
        payload = {}

    event_type, pnid = _classify_event(payload)

    async with AsyncSessionLocal() as session:
        # Idempotent insert into audit table.
        ev = WhatsAppWebhookEvent(
            payload_sha256=digest,
            phone_number_id=pnid,
            event_type=event_type,
            signature_valid=sig_ok,
            raw_json=raw_body.decode("utf-8", errors="replace")[:50000],
            processed=False,
        )
        session.add(ev)
        try:
            await session.commit()
        except IntegrityError:
            await session.rollback()
            # Allow safe retry when an earlier attempt failed mid-processing.
            res = await session.execute(
                select(WhatsAppWebhookEvent).where(WhatsAppWebhookEvent.payload_sha256 == digest)
            )
            prev = res.scalar_one_or_none()
            if prev and prev.processed:
                return {"ok": True, "signature_valid": True, "duplicate": True,
                        "event_type": event_type, "received": 0, "stored": 0, "statuses": 0}
            # else: fall through and re-process the payload.

    try:
        result = await handle_webhook(payload)
        async with AsyncSessionLocal() as session:
            await session.execute(
                update(WhatsAppWebhookEvent)
                .where(WhatsAppWebhookEvent.payload_sha256 == digest)
                .values(processed=True)
            )
            await session.commit()
        return {"ok": True, "signature_valid": True, "duplicate": False,
                "event_type": event_type, **result}
    except Exception as e:
        logger.exception("WA process_event failed")
        async with AsyncSessionLocal() as session:
            await session.execute(
                update(WhatsAppWebhookEvent)
                .where(WhatsAppWebhookEvent.payload_sha256 == digest)
                .values(process_error=str(e)[:1000])
            )
            await session.commit()
        return {"ok": False, "signature_valid": True, "duplicate": False,
                "event_type": event_type, "error": str(e)[:200]}


# ─── Read API ─────────────────────────────────────────────────────────────────

async def list_messages(session: AsyncSession, user: User, limit: int = 50) -> List[WhatsAppMessage]:
    res = await session.execute(
        select(WhatsAppMessage).where(WhatsAppMessage.user_id == user.id)
        .order_by(WhatsAppMessage.received_at.desc().nullslast(), WhatsAppMessage.id.desc())
        .limit(limit)
    )
    return res.scalars().all()


async def get_message(session: AsyncSession, user: User, mid: int) -> Optional[WhatsAppMessage]:
    res = await session.execute(
        select(WhatsAppMessage).where(
            WhatsAppMessage.id == mid,
            WhatsAppMessage.user_id == user.id,
        )
    )
    return res.scalar_one_or_none()


async def list_accounts(session: AsyncSession, user: User) -> List[IntegrationAccount]:
    res = await session.execute(
        select(IntegrationAccount).where(
            IntegrationAccount.user_id == user.id,
            IntegrationAccount.provider == PROVIDER_WHATSAPP,
        ).order_by(IntegrationAccount.created_at.desc())
    )
    return res.scalars().all()
