"""Yandex Mail integration via IMAP (stdlib).

Credentials shape (stored encrypted):
  { "login": "user@yandex.ru", "app_password": "xxxx xxxx xxxx xxxx" }

Uses Yandex's "пароль для приложения" (NOT the regular account password).
"""
import asyncio
import email
import imaplib
import re
from datetime import datetime
from email.header import decode_header, make_header
from email.utils import parseaddr, parsedate_to_datetime
from typing import List, Dict
from .normalized import NormalizedItem


YANDEX_IMAP = "imap.yandex.ru"


def _decode(s):
    if not s:
        return ""
    try:
        return str(make_header(decode_header(s)))
    except Exception:
        return s


def _get_text(msg) -> str:
    if msg.is_multipart():
        for part in msg.walk():
            ct = part.get_content_type()
            disp = str(part.get("Content-Disposition") or "")
            if ct == "text/plain" and "attachment" not in disp:
                try:
                    return part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8", errors="replace")
                except Exception:
                    continue
        for part in msg.walk():
            if part.get_content_type() == "text/html":
                try:
                    html = part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8", errors="replace")
                    return re.sub(r"<[^>]+>", " ", html)
                except Exception:
                    continue
    else:
        try:
            payload = msg.get_payload(decode=True)
            if payload:
                text = payload.decode(msg.get_content_charset() or "utf-8", errors="replace")
                if msg.get_content_type() == "text/html":
                    return re.sub(r"<[^>]+>", " ", text)
                return text
        except Exception:
            pass
    return ""


def _fetch_sync(login: str, app_password: str, max_results: int) -> List[NormalizedItem]:
    items: List[NormalizedItem] = []
    M = imaplib.IMAP4_SSL(YANDEX_IMAP, 993)
    try:
        M.login(login, app_password)
        M.select("INBOX", readonly=True)
        # latest N
        typ, data = M.search(None, "ALL")
        if typ != "OK":
            return items
        ids = data[0].split()[-max_results:]
        for num in reversed(ids):
            typ, msg_data = M.fetch(num, "(RFC822 UID)")
            if typ != "OK" or not msg_data:
                continue
            uid = None
            raw = None
            for part in msg_data:
                if isinstance(part, tuple):
                    raw = part[1]
                    m = re.search(rb"UID (\d+)", part[0])
                    if m:
                        uid = m.group(1).decode()
            if not raw:
                continue
            try:
                msg = email.message_from_bytes(raw)
            except Exception:
                continue
            subject = _decode(msg.get("Subject") or "(без темы)")
            from_raw = _decode(msg.get("From") or "")
            sender_name, sender_email = parseaddr(from_raw)
            try:
                received = parsedate_to_datetime(msg.get("Date")) if msg.get("Date") else None
                if received and received.tzinfo:
                    received = received.astimezone().replace(tzinfo=None)
            except Exception:
                received = None
            body = _get_text(msg)[:8000]
            snippet = (body or "").strip().replace("\n", " ")[:200]
            ext_id = uid or msg.get("Message-ID") or f"yamsg-{num.decode()}"

            # Headers needed by the triage pipeline (list-unsubscribe etc.)
            headers_dict = {}
            for k in ("List-Unsubscribe", "Auto-Submitted", "Precedence",
                      "Reply-To", "To"):
                v = msg.get(k)
                if v:
                    headers_dict[k.lower()] = _decode(v)

            attachments = []
            if msg.is_multipart():
                for part in msg.walk():
                    disp = str(part.get("Content-Disposition") or "")
                    if "attachment" in disp.lower():
                        fname = _decode(part.get_filename() or "")
                        attachments.append({
                            "filename": fname,
                            "mime": part.get_content_type() or "",
                            "size": 0,
                        })

            items.append(NormalizedItem(
                source="yandex",
                external_id=str(ext_id),
                kind="email",
                sender_email=(sender_email or "").lower() or None,
                sender_name=sender_name or None,
                subject_or_title=subject,
                snippet=snippet,
                body_text=body,
                received_at=received,
                thread_id=msg.get("In-Reply-To") or msg.get("References", "").split(" ")[0] if msg.get("References") else None,
                headers=headers_dict,
                attachments=attachments,
                to=headers_dict.get("to", ""),
            ))
    finally:
        try:
            M.logout()
        except Exception:
            pass
    return items


class YandexSource:
    name = "yandex"

    @staticmethod
    async def fetch_recent(creds: Dict, max_results: int = 20, query: str = None) -> List[NormalizedItem]:
        login = creds["login"]
        pwd = creds["app_password"]
        return await asyncio.to_thread(_fetch_sync, login, pwd, max_results)
