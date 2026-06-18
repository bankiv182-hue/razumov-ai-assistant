"""Secret/PII redaction for log records and audit events.

Use `redact(value)` to mask anything that looks like a credential or token
before passing to a logger. Use `redact_dict(d)` for structured payloads.
"""
from __future__ import annotations

import re
from typing import Any

# Keys that should always be masked, case-insensitive substring match.
_SECRET_KEYS = (
    "password", "passwd", "secret", "token", "access_token", "refresh_token",
    "api_key", "apikey", "authorization", "auth", "cookie", "set-cookie",
    "session", "credential", "credentials", "credentials_enc", "code_hash",
    "verify_token", "fernet", "encryption_key", "private_key", "client_secret",
)

# Patterns for raw secret-shaped tokens in free text.
_TOKEN_RE = re.compile(
    r"\b("
    r"sk-[A-Za-z0-9_\-]{20,}"           # OpenAI keys
    r"|EAA[A-Za-z0-9_\-]{20,}"          # Meta long-lived tokens
    r"|ghp_[A-Za-z0-9]{20,}"            # GitHub PAT
    r"|[A-Za-z0-9_\-]{32,}\.[A-Za-z0-9_\-]{16,}"  # JWT-ish
    r")\b"
)
_BEARER_RE = re.compile(r"(Bearer\s+)([A-Za-z0-9._\-]{8,})", re.IGNORECASE)
_EMAIL_RE = re.compile(r"\b[\w.\-+]+@[\w.\-]+\.[A-Za-z]{2,}\b")


def _mask(s: str) -> str:
    if not s:
        return s
    if len(s) <= 6:
        return "***"
    return f"{s[:2]}***{s[-2:]}"


def redact(value: Any) -> Any:
    """Best-effort redaction for a single value (recurses into dict/list)."""
    if value is None:
        return None
    if isinstance(value, dict):
        return redact_dict(value)
    if isinstance(value, (list, tuple)):
        return [redact(v) for v in value]
    if isinstance(value, str):
        s = _BEARER_RE.sub(lambda m: m.group(1) + _mask(m.group(2)), value)
        s = _TOKEN_RE.sub(lambda m: _mask(m.group(0)), s)
        # Mask email local-parts in free text (keep domain for triage).
        s = _EMAIL_RE.sub(lambda m: _mask(m.group(0).split("@")[0]) + "@" + m.group(0).split("@")[1], s)
        return s
    return value


def redact_dict(d: dict) -> dict:
    """Return a copy of `d` with secret-like keys masked."""
    out: dict = {}
    for k, v in d.items():
        kl = str(k).lower()
        if any(s in kl for s in _SECRET_KEYS):
            out[k] = "***" if v else v
            continue
        out[k] = redact(v)
    return out
