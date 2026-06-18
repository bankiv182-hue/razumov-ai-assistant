"""Public façade for the WhatsApp Business connector.

Re-exports the underlying implementation in `whatsapp_connector.py` under the
naming requested by the integration spec. New code should import from here:

    from services.whatsapp_business_connector import process_event, send_message
"""
from services.whatsapp_connector import (  # noqa: F401
    process_event,
    handle_webhook,
    verify_signature,
    normalize_payload,
    normalize_statuses,
    list_messages,
    get_message,
    list_accounts,
    PROVIDER_WHATSAPP,
    VERIFY_TOKEN,
    APP_SECRET,
)

import json
import logging
from typing import Optional, Dict, Any
from datetime import datetime
import os

import httpx
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from database import AsyncSessionLocal
from database.models import (
    WhatsAppMessage, IntegrationAccount, User, VIS_PRIVATE,
)

logger = logging.getLogger(__name__)

GRAPH_BASE = "https://graph.facebook.com/v20.0"


async def send_message(
    user: User,
    to_phone: str,
    text: str,
    *,
    phone_number_id: Optional[str] = None,
    access_token: Optional[str] = None,
) -> Dict[str, Any]:
    """Send an outbound WhatsApp text message via Cloud API.

    Resolution order for credentials:
    1. Caller arguments.
    2. User's IntegrationAccount(provider='whatsapp') credentials_enc JSON.
    3. WHATSAPP_PHONE_NUMBER_ID + WHATSAPP_ACCESS_TOKEN env vars (single-tenant).
    """
    pnid = phone_number_id
    token = access_token
    account: Optional[IntegrationAccount] = None

    async with AsyncSessionLocal() as session:
        if not (pnid and token):
            res = await session.execute(
                select(IntegrationAccount).where(
                    IntegrationAccount.user_id == user.id,
                    IntegrationAccount.provider == PROVIDER_WHATSAPP,
                ).order_by(IntegrationAccount.id.desc()).limit(1)
            )
            account = res.scalar_one_or_none()
            if account:
                pnid = pnid or account.account_email
                try:
                    from services.crypto import decrypt_json
                    creds = decrypt_json(account.credentials_enc) or {}
                    token = token or creds.get("access_token")
                except Exception:
                    pass

        pnid = pnid or os.environ.get("WHATSAPP_PHONE_NUMBER_ID", "")
        token = token or os.environ.get("WHATSAPP_ACCESS_TOKEN", "")

        if not pnid or not token:
            return {"ok": False, "error": "WhatsApp credentials not configured"}

        url = f"{GRAPH_BASE}/{pnid}/messages"
        headers = {"Authorization": f"Bearer {token}"}
        body = {
            "messaging_product": "whatsapp",
            "to": to_phone,
            "type": "text",
            "text": {"body": text[:4096]},
        }

        try:
            async with httpx.AsyncClient(timeout=15) as cli:
                r = await cli.post(url, headers=headers, json=body)
            data = r.json() if r.headers.get("content-type", "").startswith("application/json") else {"raw": r.text}
        except Exception as e:
            logger.warning("WA send failed: %s", e)
            return {"ok": False, "error": str(e)[:200]}

        if r.status_code >= 400:
            return {"ok": False, "status_code": r.status_code, "response": data}

        wamid = (((data.get("messages") or [{}])[0]) or {}).get("id") or f"out-{datetime.utcnow().timestamp()}"
        wa = WhatsAppMessage(
            user_id=user.id,
            workspace_id=(account.workspace_id if account else None),
            visibility=VIS_PRIVATE,
            external_id=wamid,
            sender=f"→ {to_phone}",
            sender_phone=to_phone,
            text=text,
            received_at=datetime.utcnow(),
            metadata_json=json.dumps({"outbound": True, "phone_number_id": pnid}),
            ai_processed=True,
            integration_account_id=(account.id if account else None),
            phone_number_id=pnid,
            wa_message_type="text",
            is_outbound=True,
            delivery_status="sent",
        )
        session.add(wa)
        try:
            await session.commit()
            await session.refresh(wa)
        except Exception:
            await session.rollback()
        return {"ok": True, "message_id": wamid, "wa_id": wa.id if wa else None}
