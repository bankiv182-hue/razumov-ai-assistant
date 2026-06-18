"""Gmail integration via raw REST API + httpx (no extra deps)."""
import base64
import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime, parseaddr
from typing import List, Dict, Any
import httpx

from .normalized import NormalizedItem
from .oauth_google import get_access_token


GMAIL_API = "https://gmail.googleapis.com/gmail/v1/users/me"


async def _api(creds: Dict, path: str, params: Dict = None) -> Dict:
    token = await get_access_token(creds)
    async with httpx.AsyncClient(timeout=30) as cli:
        r = await cli.get(
            f"{GMAIL_API}{path}",
            headers={"Authorization": f"Bearer {token}"},
            params=params or {},
        )
        r.raise_for_status()
        return r.json()


def _decode_body(part: Dict) -> str:
    body = part.get("body", {})
    data = body.get("data")
    if not data:
        return ""
    try:
        return base64.urlsafe_b64decode(data + "==").decode("utf-8", errors="replace")
    except Exception:
        return ""


def _extract_attachments(payload: Dict, out: List[Dict[str, Any]]) -> None:
    """Walk Gmail payload tree and collect {filename, mime, size}.

    We only collect metadata — the actual attachment body is NOT downloaded.
    """
    if not payload:
        return
    fname = payload.get("filename") or ""
    body = payload.get("body") or {}
    has_attachment_id = bool(body.get("attachmentId"))
    if fname or has_attachment_id:
        out.append({
            "filename": fname,
            "mime": payload.get("mimeType") or "",
            "size": int(body.get("size") or 0),
        })
    for p in payload.get("parts") or []:
        _extract_attachments(p, out)


def _extract_text(payload: Dict) -> str:
    if not payload:
        return ""
    mime = payload.get("mimeType", "")
    if mime.startswith("text/plain"):
        return _decode_body(payload)
    parts = payload.get("parts") or []
    for p in parts:
        if p.get("mimeType", "").startswith("text/plain"):
            return _decode_body(p)
    # fall back to html stripped
    for p in parts:
        if p.get("mimeType", "").startswith("text/html"):
            html = _decode_body(p)
            return re.sub(r"<[^>]+>", " ", html)
    if mime.startswith("text/html"):
        return re.sub(r"<[^>]+>", " ", _decode_body(payload))
    return ""


def _headers_to_dict(headers: List[Dict]) -> Dict[str, str]:
    return {h["name"].lower(): h["value"] for h in (headers or [])}


class GmailSource:
    name = "gmail"

    @staticmethod
    async def fetch_recent(creds: Dict, max_results: int = 20, query: str = "newer_than:2d -category:promotions -category:social") -> List[NormalizedItem]:
        items: List[NormalizedItem] = []
        listing = await _api(creds, "/messages", {"maxResults": max_results, "q": query})
        for msg in listing.get("messages", []):
            try:
                full = await _api(creds, f"/messages/{msg['id']}", {"format": "full"})
            except Exception:
                continue
            payload = full.get("payload", {})
            headers = _headers_to_dict(payload.get("headers", []))
            from_raw = headers.get("from", "")
            sender_name, sender_email = parseaddr(from_raw)
            subject = headers.get("subject", "(без темы)")
            date_str = headers.get("date")
            try:
                received = parsedate_to_datetime(date_str) if date_str else None
                if received and received.tzinfo:
                    received = received.astimezone(timezone.utc).replace(tzinfo=None)
            except Exception:
                received = None
            snippet = full.get("snippet", "")
            body = _extract_text(payload)[:8000]
            attachments: List[Dict[str, Any]] = []
            _extract_attachments(payload, attachments)
            items.append(NormalizedItem(
                source="gmail",
                external_id=full["id"],
                thread_id=full.get("threadId"),
                kind="email",
                sender_email=(sender_email or "").lower() or None,
                sender_name=sender_name or None,
                subject_or_title=subject,
                snippet=snippet,
                body_text=body,
                received_at=received,
                labels=full.get("labelIds", []),
                raw_metadata={"sizeEstimate": full.get("sizeEstimate")},
                headers=headers,
                attachments=attachments,
                to=headers.get("to", "") or "",
            ))
        return items
