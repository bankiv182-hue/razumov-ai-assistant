"""Email triage pipeline.

Goal: stop summarising every email. Decide for each message whether the
user must act, whether the AI should silently handle it, or whether it is
plain marketing/notification noise to be parked.

Design:
- ``EmailTriageResult`` is a strict Pydantic model — the LLM returns JSON
  through ``services.llm.chat_json`` and we validate it before doing
  anything. Fields outside the contract are dropped.
- ``triage_email`` blends three signals:
    1. Sender rules (``always_*`` / ``important`` / ``ignored``) — hard
       overrides, evaluated first.
    2. Cheap heuristics — list-unsubscribe header, noreply patterns,
       attachment kinds, marketing keywords, action keywords. They never
       *create* a task on their own; they bias the LLM by passing it a
       short ``hints`` block, and they short-circuit the LLM call entirely
       for clearly noisy mail (saves tokens + latency).
    3. The LLM itself, with a structured-output system prompt explaining
       that we already read mail manually.

The classifier is deterministic for the obvious cases and falls back to
``ai_handle`` (the safe middle ground) on any uncertainty / parse error.

Security:
- Bodies are truncated to ``MAX_BODY_CHARS`` before reaching the LLM.
- We never log full body / tokens / credentials. Only category + reason.
- Attachment *content* is never sent to the LLM — only filename + mime.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime
from typing import Any, Iterable, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from services.llm import chat_json
from database.models import (
    RULE_IMPORTANT, RULE_IGNORED,
    RULE_ALWAYS_TASK, RULE_NEVER_TASK, RULE_AI_HANDLE,
    TRIAGE_IMPORTANT_TASK, TRIAGE_AI_HANDLE, TRIAGE_IGNORE,
)

logger = logging.getLogger(__name__)


MAX_BODY_CHARS = 4500
MAX_SUBJECT_CHARS = 300

CategoryT = Literal["important_task", "ai_handle", "ignore_or_marketing"]
PriorityT = Literal["low", "medium", "high", "urgent"]
ActionT = Literal["summarize", "draft_reply", "archive_silently", "monitor", "none"]


# ─── Pydantic contract ──────────────────────────────────────────────────────


class EmailTriageResult(BaseModel):
    """Validated structured output of the triage classifier."""
    model_config = ConfigDict(extra="ignore")

    category: CategoryT
    confidence: float = Field(ge=0.0, le=1.0)
    importance_score: int = Field(ge=0, le=100)
    is_human_sender: bool = False
    has_important_attachment: bool = False
    requires_user_action: bool = False
    should_create_task: bool = False
    should_notify_user: bool = False
    short_summary: str = Field(default="", max_length=600)
    reasoning_short: str = Field(default="", max_length=400)
    suggested_task_title: Optional[str] = Field(default=None, max_length=200)
    suggested_task_description: Optional[str] = Field(default=None, max_length=2000)
    suggested_deadline_iso: Optional[str] = Field(default=None, max_length=64)
    suggested_priority: PriorityT = "medium"
    suggested_labels: List[str] = Field(default_factory=list)
    suggested_ai_action: ActionT = "none"

    @field_validator("suggested_labels", mode="before")
    @classmethod
    def _labels_to_list(cls, v: Any) -> List[str]:
        if v is None:
            return []
        if isinstance(v, str):
            return [v[:64]]
        try:
            return [str(x)[:64] for x in v][:10]
        except TypeError:
            return []

    @field_validator("suggested_deadline_iso", mode="before")
    @classmethod
    def _empty_to_none(cls, v: Any) -> Optional[str]:
        if v in ("", None):
            return None
        return str(v)


# ─── Heuristics ─────────────────────────────────────────────────────────────


_NOREPLY_RE = re.compile(
    r"(?:^|[<\s])(?:no[\-_.]?reply|noreply|donotreply|do[\-_.]?not[\-_.]?reply"
    r"|newsletter|news|notifications?|notify|digest|updates?|info|hello|"
    r"marketing|promo|offers?|news@|deals?|hi@|team@|support@auto)",
    re.IGNORECASE,
)

_ACTION_KEYWORDS_RU = (
    "срочно", "прошу", "нужно", "согласовать", "согласуйте", "подпиши", "подпишите",
    "оплатить", "оплати", "договор", "счет", "счёт", "акт", "встреча", "созвон",
    "звонок", "дедлайн", "до завтра", "сегодня", "до конца недели", "напоминаю",
    "напоминание", "ответьте", "жду ответ", "пришлите", "вышлите", "проверьте",
)
_ACTION_KEYWORDS_EN = (
    "urgent", "asap", "please", "request", "approve", "sign", "contract",
    "invoice", "payment", "deadline", "meeting", "call", "review", "send",
    "kindly", "by tomorrow", "today",
)

_MARKETING_KEYWORDS = (
    "unsubscribe", "отписаться", "промокод", "распродажа", "скидк",
    "вебинар", "новости", "дайджест", "newsletter", "promotion",
    "% off", "акция", "sale ", "deals",
)

_IMPORTANT_ATTACH_EXT = (
    ".pdf", ".docx", ".doc", ".xlsx", ".xls", ".csv",
    ".zip", ".rar", ".7z", ".pptx", ".ppt", ".odt", ".ods",
)
_IMPORTANT_ATTACH_KEYWORDS = (
    "договор", "контракт", "счет", "счёт", "акт", "спецификац",
    "коммерческ", "оферт", "приложение", "отчет", "отчёт",
    "выписк", "скан", "паспорт", "инн", "квитанц",
    "contract", "invoice", "report", "statement", "agreement", "scan",
)


def _has(text: str, needles: Iterable[str]) -> bool:
    if not text:
        return False
    low = text.lower()
    return any(n in low for n in needles)


_IMPORTANT_MIMES = (
    "application/pdf",
    "application/msword",
    "application/vnd.openxmlformats-officedocument",  # docx/xlsx/pptx prefix
    "application/vnd.ms-excel",
    "application/vnd.ms-powerpoint",
    "application/vnd.oasis.opendocument",
    "application/zip",
    "application/x-rar-compressed",
    "application/x-7z-compressed",
)


def attachment_is_important(filename: str, mime: str = "") -> bool:
    """A filename + mime pair looks like a real business document.

    Either signal alone is enough — empty filenames (Gmail forwarded mail
    often has unnamed PDFs) must NOT bypass safety.
    """
    name = (filename or "").lower()
    m = (mime or "").lower()
    if name and any(name.endswith(ext) for ext in _IMPORTANT_ATTACH_EXT):
        return True
    if m and any(m.startswith(p) for p in _IMPORTANT_MIMES):
        return True
    return False


def _heuristic_signals(
    *,
    sender_email: str,
    sender_name: str,
    subject: str,
    body: str,
    headers: Optional[dict],
    attachments: Optional[List[dict]],
) -> dict:
    headers = {k.lower(): v for k, v in (headers or {}).items()}
    attach = attachments or []

    has_unsub = "list-unsubscribe" in headers or _has(body, ("unsubscribe", "отписаться"))
    auto_submitted = (headers.get("auto-submitted") or "").lower() not in ("", "no")
    precedence = (headers.get("precedence") or "").lower() in ("bulk", "list", "junk")
    looks_noreply = bool(_NOREPLY_RE.search(sender_email or "")) or bool(_NOREPLY_RE.search(sender_name or ""))

    has_important_attach = any(
        attachment_is_important(a.get("filename", ""), a.get("mime", ""))
        for a in attach
    )
    attach_summary = [
        f"{a.get('filename','?')} ({a.get('mime','?')})"
        for a in attach[:8]
    ]

    has_action_words = (
        _has(subject, _ACTION_KEYWORDS_RU) or _has(subject, _ACTION_KEYWORDS_EN)
        or _has(body, _ACTION_KEYWORDS_RU) or _has(body, _ACTION_KEYWORDS_EN)
    )
    has_marketing_words = _has(subject, _MARKETING_KEYWORDS) or _has(body, _MARKETING_KEYWORDS)

    is_likely_marketing = (
        has_unsub or auto_submitted or precedence or has_marketing_words
    ) and not has_important_attach and not has_action_words

    return {
        "has_unsub": has_unsub,
        "auto_submitted": auto_submitted,
        "precedence_bulk": precedence,
        "looks_noreply": looks_noreply,
        "has_important_attachment": has_important_attach,
        "attachment_summary": attach_summary,
        "has_action_words": has_action_words,
        "has_marketing_words": has_marketing_words,
        "is_likely_marketing": is_likely_marketing,
    }


def _short_circuit_marketing(signals: dict) -> Optional[EmailTriageResult]:
    """Cheap pre-LLM verdict for textbook newsletters/notifications.

    Saves an LLM call when the email is clearly bulk AND has no important
    attachment AND no action keywords. We deliberately do NOT short-circuit
    on `looks_noreply` alone — banks and gov use noreply addresses.
    """
    if signals["is_likely_marketing"] and signals["looks_noreply"]:
        return EmailTriageResult(
            category=TRIAGE_IGNORE,
            confidence=0.9,
            importance_score=5,
            is_human_sender=False,
            has_important_attachment=False,
            requires_user_action=False,
            should_create_task=False,
            should_notify_user=False,
            short_summary="Маркетинговая рассылка / автоматическое уведомление.",
            reasoning_short="list-unsubscribe + noreply + нет вложений и action-слов.",
            suggested_ai_action="archive_silently",
        )
    return None


# ─── Sender rule overrides ──────────────────────────────────────────────────


def _apply_sender_rule(rule: Optional[str], result: EmailTriageResult) -> EmailTriageResult:
    """Sender rules override AI but never bypass safety on important attachments."""
    if rule is None:
        return result
    data = result.model_dump()

    if rule == RULE_IGNORED:
        # NEVER auto-ignore an email with a real document attachment.
        if result.has_important_attachment or result.importance_score >= 80:
            data["category"] = TRIAGE_AI_HANDLE
            data["should_create_task"] = False
            data["should_notify_user"] = False
            data["reasoning_short"] = (
                "Sender в игноре, но вложение/важность требуют тихой обработки ИИ."
            )
        else:
            data["category"] = TRIAGE_IGNORE
            data["should_create_task"] = False
            data["should_notify_user"] = False
            data["suggested_ai_action"] = "archive_silently"
    elif rule == RULE_IMPORTANT:
        # Promote at least to ai_handle; if AI already wanted a task, keep it.
        if data["category"] == TRIAGE_IGNORE:
            data["category"] = TRIAGE_AI_HANDLE
        data["importance_score"] = max(data["importance_score"], 70)
        data["should_notify_user"] = True
    elif rule == RULE_ALWAYS_TASK:
        data["category"] = TRIAGE_IMPORTANT_TASK
        data["should_create_task"] = True
        data["requires_user_action"] = True
        data["confidence"] = max(data["confidence"], 0.85)
    elif rule == RULE_NEVER_TASK:
        data["should_create_task"] = False
        if data["category"] == TRIAGE_IMPORTANT_TASK:
            data["category"] = TRIAGE_AI_HANDLE
    elif rule == RULE_AI_HANDLE:
        if not result.has_important_attachment:
            data["category"] = TRIAGE_AI_HANDLE
            data["should_create_task"] = False
            data["should_notify_user"] = data["importance_score"] >= 65

    return EmailTriageResult.model_validate(data)


# ─── LLM prompt ─────────────────────────────────────────────────────────────


_SYSTEM_PROMPT = (
    "You are an executive email triage assistant. Your job is not to summarize "
    "every email, but to decide whether the user must act. The user already "
    "reads email manually, so do not over-notify. Prioritize real human "
    "requests, deadlines, business/legal/financial documents, contracts, "
    "invoices, reports, and important attachments. Suppress ads, newsletters, "
    "mass notifications, promotions, and automated messages unless they "
    "contain a clear user action or important document. When uncertain, prefer "
    "'ai_handle' over 'important_task'. Return STRICT JSON matching the schema "
    "exactly. Use Russian for short_summary, reasoning_short, "
    "suggested_task_title and suggested_task_description.\n"
    "\n"
    "RU: Ты — ассистент директора по разбору почты. Твоя задача — не "
    "пересказывать все письма, а определить, требует ли письмо действия "
    "пользователя. Пользователь и так смотрит почту, поэтому не нужно "
    "отвлекать его рекламой, рассылками и обычными уведомлениями. Важными "
    "считай письма от живых людей с просьбой, дедлайном, согласованием, "
    "счётом, актом, договором, отчётом, важным вложением. Сомневаешься — "
    "ставь 'ai_handle' (без уведомления).\n"
    "\n"
    "JSON schema (return ONLY this object, no markdown):\n"
    "{\n"
    '  "category": "important_task" | "ai_handle" | "ignore_or_marketing",\n'
    '  "confidence": 0..1,\n'
    '  "importance_score": 0..100,\n'
    '  "is_human_sender": bool,\n'
    '  "has_important_attachment": bool,\n'
    '  "requires_user_action": bool,\n'
    '  "should_create_task": bool,\n'
    '  "should_notify_user": bool,\n'
    '  "short_summary": str,\n'
    '  "reasoning_short": str,\n'
    '  "suggested_task_title": str|null,\n'
    '  "suggested_task_description": str|null,\n'
    '  "suggested_deadline_iso": str|null,\n'
    '  "suggested_priority": "low"|"medium"|"high"|"urgent",\n'
    '  "suggested_labels": [str],\n'
    '  "suggested_ai_action": "summarize"|"draft_reply"|"archive_silently"|"monitor"|"none"\n'
    "}"
)


def _build_user_prompt(
    *, sender_email: str, sender_name: str, to: str, subject: str,
    body: str, signals: dict, headers: Optional[dict],
) -> str:
    today = datetime.now().strftime("%Y-%m-%d %H:%M")
    h = headers or {}
    hdr_lines = []
    for k in ("list-unsubscribe", "auto-submitted", "precedence", "reply-to"):
        v = h.get(k) or h.get(k.lower())
        if v:
            hdr_lines.append(f"{k}: {str(v)[:200]}")
    parts = [
        f"Сегодня: {today}",
        f"От: {sender_name or ''} <{sender_email or ''}>",
    ]
    if to:
        parts.append(f"Кому: {to[:200]}")
    parts.append(f"Тема: {(subject or '')[:MAX_SUBJECT_CHARS]}")
    if hdr_lines:
        parts.append("Заголовки: " + " | ".join(hdr_lines))
    if signals.get("attachment_summary"):
        parts.append("Вложения: " + ", ".join(signals["attachment_summary"]))
    parts.append("")
    parts.append("Подсказки эвристики (для контекста, не догма):")
    parts.append(
        f"- list-unsubscribe={signals['has_unsub']}, "
        f"noreply={signals['looks_noreply']}, "
        f"important_attach={signals['has_important_attachment']}, "
        f"action_words={signals['has_action_words']}, "
        f"marketing_words={signals['has_marketing_words']}"
    )
    parts.append("")
    parts.append("Тело письма (обрезано):")
    parts.append((body or "")[:MAX_BODY_CHARS])
    return "\n".join(parts)


# ─── Main entry point ──────────────────────────────────────────────────────


async def triage_email(
    *,
    sender_email: str,
    sender_name: str = "",
    to: str = "",
    subject: str = "",
    body: str = "",
    headers: Optional[dict] = None,
    attachments: Optional[List[dict]] = None,
    sender_rule: Optional[str] = None,
) -> EmailTriageResult:
    """Classify a single email. Never raises — always returns a valid result.

    ``attachments`` is a list of ``{"filename": str, "mime": str}`` dicts.
    Body content of attachments is NEVER sent to the LLM.
    """
    signals = _heuristic_signals(
        sender_email=sender_email or "",
        sender_name=sender_name or "",
        subject=subject or "",
        body=body or "",
        headers=headers,
        attachments=attachments,
    )

    # Hard ignore for sender_rule == ignored happens AFTER AI runs (so we can
    # still upgrade on important attachment). But we can short-circuit clear
    # marketing without paying for an LLM call.
    short = _short_circuit_marketing(signals)
    if short is not None and sender_rule != RULE_IMPORTANT:
        return _apply_sender_rule(sender_rule, short)

    user_prompt = _build_user_prompt(
        sender_email=sender_email or "",
        sender_name=sender_name or "",
        to=to or "",
        subject=subject or "",
        body=body or "",
        signals=signals,
        headers=headers,
    )

    raw = await chat_json(
        system=_SYSTEM_PROMPT,
        user=user_prompt,
        temperature=0.1,
        max_tokens=600,
        default={
            "category": TRIAGE_AI_HANDLE,
            "confidence": 0.4,
            "importance_score": 30,
            "is_human_sender": False,
            "has_important_attachment": signals["has_important_attachment"],
            "requires_user_action": False,
            "should_create_task": False,
            "should_notify_user": False,
            "short_summary": (subject or "")[:200],
            "reasoning_short": "Не удалось разобрать ответ AI — мягкая категория.",
            "suggested_priority": "medium",
            "suggested_labels": [],
            "suggested_ai_action": "summarize",
        },
    )

    # Heuristic floor: if there's an important attachment, never go below ai_handle.
    if signals["has_important_attachment"]:
        raw["has_important_attachment"] = True
        if raw.get("category") == TRIAGE_IGNORE:
            raw["category"] = TRIAGE_AI_HANDLE

    try:
        result = EmailTriageResult.model_validate(raw)
    except Exception as e:
        logger.warning("triage validation failed (%s); falling back to ai_handle", e)
        result = EmailTriageResult(
            category=TRIAGE_AI_HANDLE,
            confidence=0.4,
            importance_score=30,
            short_summary=(subject or "")[:200],
            reasoning_short="AI-ответ не прошёл валидацию.",
            has_important_attachment=signals["has_important_attachment"],
            suggested_ai_action="summarize",
        )

    return _apply_sender_rule(sender_rule, result)


# ─── Routing settings (defaults; per-user overrides can come later) ────────


class TriageSettings:
    """Static defaults — can be promoted to a DB table later without
    changing the call sites."""
    enabled: bool = True
    auto_create_tasks: bool = True
    notify_important_tasks: bool = True
    min_confidence_auto_task: float = 0.75
    min_confidence_suggestion: float = 0.55
    min_importance_notify: int = 65
    handle_marketing_silently: bool = True
    create_tasks_from_attachments: bool = True
    allow_ai_draft_replies: bool = True
    allow_ai_send_replies: bool = False


def decide_routing(
    result: EmailTriageResult,
    settings: TriageSettings = TriageSettings,
    *,
    sender_is_important: bool = False,
) -> dict:
    """Map a triage result + settings into a concrete routing decision.

    Tasks are auto-created from email ONLY when the sender is in the user's
    important list (``sender_is_important`` — RULE_IMPORTANT / RULE_ALWAYS_TASK).
    Every other actionable email becomes a ``suggest`` (needs_confirmation) so
    the user explicitly approves it. AI confidence alone NEVER auto-creates a
    task — confidence only decides suggestion vs. silent AI handling.

    Returns:
        {
          "action": "create_task" | "suggest" | "ai_handle" | "ignore",
          "notify": bool,
          "suggestion_status": "needs_confirmation" | "suggested_by_ai" | None,
        }
    """
    cat = result.category
    conf = result.confidence

    if cat == TRIAGE_IMPORTANT_TASK:
        if (
            settings.auto_create_tasks
            and sender_is_important
            and result.requires_user_action
        ):
            return {
                "action": "create_task",
                "notify": settings.notify_important_tasks,
                "suggestion_status": None,
            }
        if conf >= settings.min_confidence_suggestion:
            return {
                "action": "suggest",
                "notify": True,
                "suggestion_status": "needs_confirmation",
            }
        return {
            "action": "ai_handle",
            "notify": result.importance_score >= settings.min_importance_notify,
            "suggestion_status": "suggested_by_ai",
        }

    if cat == TRIAGE_AI_HANDLE:
        return {
            "action": "ai_handle",
            "notify": (
                result.should_notify_user
                and result.importance_score >= settings.min_importance_notify
            ),
            "suggestion_status": "suggested_by_ai",
        }

    # ignore_or_marketing
    return {
        "action": "ignore",
        "notify": False,
        "suggestion_status": None,
    }
