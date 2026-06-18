"""HTML escaping helpers for Telegram messages (parse_mode='HTML').

Telegram's HTML parser is permissive — unescaped user content (task titles,
note bodies, AI output, sender names, phone numbers) can break the message
or inject formatting. ALL user/AI-controlled values MUST go through `h()`
when interpolated into HTML-formatted Telegram messages.
"""
from __future__ import annotations

from html import escape as _escape
from typing import Any


def h(value: Any) -> str:
    """Escape a value for safe inclusion in Telegram HTML messages."""
    if value is None:
        return ""
    return _escape(str(value), quote=False)


def h_block(value: Any) -> str:
    """Escape a multi-line block (preserves newlines, escapes per line)."""
    if value is None:
        return ""
    return "\n".join(_escape(line, quote=False) for line in str(value).splitlines())
