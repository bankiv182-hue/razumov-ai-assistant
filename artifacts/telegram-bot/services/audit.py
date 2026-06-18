"""Lightweight structured audit log.

Writes JSON-line events to a dedicated logger ("audit") with redacted
metadata. Used for security-relevant actions: login attempts, suggestion
confirm/reject, integration delete, member role change, etc.

Never log raw secrets — pass them through `services.redaction.redact_dict`.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import Any, Optional

from services.redaction import redact_dict

audit_logger = logging.getLogger("audit")
if not audit_logger.handlers:
    # Inherit root handlers but tag every record so it's grep-able.
    audit_logger.propagate = True


def log_event(
    action: str,
    *,
    user_id: Optional[int] = None,
    workspace_id: Optional[int] = None,
    target_type: Optional[str] = None,
    target_id: Optional[Any] = None,
    outcome: str = "ok",
    metadata: Optional[dict] = None,
    request_ip: Optional[str] = None,
) -> None:
    """Emit a structured audit event."""
    payload: dict[str, Any] = {
        "ts": datetime.utcnow().isoformat() + "Z",
        "action": action,
        "outcome": outcome,
        "user_id": user_id,
        "workspace_id": workspace_id,
        "target_type": target_type,
        "target_id": target_id,
        "ip": request_ip,
    }
    if metadata:
        payload["meta"] = redact_dict(metadata)
    try:
        audit_logger.info("AUDIT %s", json.dumps(payload, default=str, ensure_ascii=False))
    except Exception:
        # Audit must never raise into business code.
        audit_logger.info("AUDIT %s outcome=%s", action, outcome)
