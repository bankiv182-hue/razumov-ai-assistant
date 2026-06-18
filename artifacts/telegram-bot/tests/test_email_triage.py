"""Tests for email triage pipeline.

We mostly test the DETERMINISTIC parts:
- Pydantic schema validation + coercion
- Sender-rule overrides on triage results
- Routing decisions for each category × confidence band
- Heuristic helpers (attachment importance, marketing short-circuit)
- Idempotency contract (same external_id never produces a duplicate task)

LLM-dependent paths are exercised by stubbing `services.llm.chat_json` so
the tests run offline and stay fast.
"""
from __future__ import annotations

import asyncio
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

# Force SQLite for tests so we don't touch prod Postgres.
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")
# Provide harmless secrets so config import doesn't blow up.
os.environ.setdefault("OPENAI_API_KEY", "test-key")
os.environ.setdefault("TELEGRAM_BOT_TOKEN", "test-token")
os.environ.setdefault("SESSION_SECRET", "x" * 32)

from services import email_triage as et
from services.email_triage import (
    EmailTriageResult, attachment_is_important, decide_routing,
    triage_email, _heuristic_signals, _short_circuit_marketing,
    TriageSettings,
)
from database.models import (
    RULE_IMPORTANT, RULE_IGNORED, RULE_ALWAYS_TASK, RULE_NEVER_TASK,
    RULE_AI_HANDLE,
    TRIAGE_IMPORTANT_TASK, TRIAGE_AI_HANDLE, TRIAGE_IGNORE,
)
from utils.html import h


# ─── Helpers ─────────────────────────────────────────────────────────────────


def _stub_llm(monkeypatch, payload: dict):
    """Patch chat_json to return a fixed dict (validated by EmailTriageResult)."""
    async def _fake(**kw):
        return payload
    monkeypatch.setattr("services.email_triage.chat_json", _fake)


def _result(category, **overrides) -> EmailTriageResult:
    base = dict(
        category=category,
        confidence=0.8,
        importance_score=70,
        is_human_sender=True,
        has_important_attachment=False,
        requires_user_action=True,
        should_create_task=(category == TRIAGE_IMPORTANT_TASK),
        should_notify_user=True,
        short_summary="…",
        reasoning_short="…",
        suggested_priority="medium",
        suggested_labels=[],
        suggested_ai_action="none",
    )
    base.update(overrides)
    return EmailTriageResult.model_validate(base)


# ─── 1. Heuristics ───────────────────────────────────────────────────────────


def test_attachment_is_important_pdf_contract():
    assert attachment_is_important("Договор_аренды.pdf", "application/pdf") is True
    assert attachment_is_important("invoice_2026_05.pdf", "application/pdf") is True
    assert attachment_is_important("scan_001.pdf", "application/pdf") is True


def test_attachment_is_important_ignores_images():
    assert attachment_is_important("photo.jpg", "image/jpeg") is False
    assert attachment_is_important("logo.png", "image/png") is False
    assert attachment_is_important("", "") is False


def test_attachment_is_important_unnamed_pdf_via_mime():
    """Forwarded mail can have empty filename — MIME alone must trigger."""
    assert attachment_is_important("", "application/pdf") is True
    assert attachment_is_important("", "application/vnd.openxmlformats-officedocument.wordprocessingml.document") is True


def test_attachment_signal_promotes_ignored_verdict():
    """Even an LLM 'ignore' verdict gets promoted to ai_handle when an
    important attachment is present (safety floor)."""
    base = _result(TRIAGE_IGNORE, has_important_attachment=True, importance_score=10,
                   should_create_task=False, requires_user_action=False,
                   should_notify_user=False, suggested_ai_action="archive_silently")
    out = et._apply_sender_rule(RULE_IGNORED, base)
    assert out.category == TRIAGE_AI_HANDLE


def test_marketing_short_circuit_triggers_on_clear_newsletter():
    signals = _heuristic_signals(
        sender_email="newsletter@brand.com",
        sender_name="Brand News",
        subject="Подборка скидок недели",
        body="Лучшие предложения месяца. Чтобы unsubscribe — нажмите ссылку.",
        headers={"List-Unsubscribe": "<mailto:u@x>"},
        attachments=None,
    )
    verdict = _short_circuit_marketing(signals)
    assert verdict is not None
    assert verdict.category == TRIAGE_IGNORE
    assert verdict.should_create_task is False
    assert verdict.should_notify_user is False


def test_marketing_short_circuit_skipped_when_action_words_present():
    """A noreply with action keywords is not marketing."""
    signals = _heuristic_signals(
        sender_email="noreply@gov.ru",
        sender_name="ФНС",
        subject="Срочно: оплатите налог до завтра",
        body="Прошу оплатить.",
        headers={},
        attachments=None,
    )
    assert _short_circuit_marketing(signals) is None


# ─── 2. Pydantic schema ──────────────────────────────────────────────────────


def test_schema_rejects_invalid_category():
    with pytest.raises(Exception):
        EmailTriageResult.model_validate({
            "category": "lol_unknown",
            "confidence": 0.5, "importance_score": 50,
        })


def test_schema_clamps_extra_fields():
    """extra='ignore' so future LLM additions don't break old code."""
    r = EmailTriageResult.model_validate({
        "category": "ai_handle", "confidence": 0.5, "importance_score": 50,
        "spurious_field": "ignored",
    })
    assert not hasattr(r, "spurious_field")


def test_schema_coerces_label_string_to_list():
    r = EmailTriageResult.model_validate({
        "category": "ai_handle", "confidence": 0.5, "importance_score": 50,
        "suggested_labels": "single",
    })
    assert r.suggested_labels == ["single"]


def test_schema_empty_deadline_becomes_none():
    r = EmailTriageResult.model_validate({
        "category": "ai_handle", "confidence": 0.5, "importance_score": 50,
        "suggested_deadline_iso": "",
    })
    assert r.suggested_deadline_iso is None


# ─── 3. Sender-rule overrides ────────────────────────────────────────────────


def test_rule_ignored_silences_normal_email():
    base = _result(TRIAGE_IMPORTANT_TASK, has_important_attachment=False, importance_score=40)
    out = et._apply_sender_rule(RULE_IGNORED, base)
    assert out.category == TRIAGE_IGNORE
    assert out.should_notify_user is False


def test_rule_ignored_does_NOT_silence_important_attachment():
    """Safety: never suppress a contract/invoice silently."""
    base = _result(TRIAGE_IMPORTANT_TASK, has_important_attachment=True)
    out = et._apply_sender_rule(RULE_IGNORED, base)
    # Falls back to ai_handle, NOT ignore — user can still find it.
    assert out.category == TRIAGE_AI_HANDLE


def test_rule_important_promotes_low_confidence():
    base = _result(TRIAGE_AI_HANDLE, importance_score=20, should_notify_user=False)
    out = et._apply_sender_rule(RULE_IMPORTANT, base)
    assert out.importance_score >= 70
    assert out.should_notify_user is True


def test_rule_always_task_forces_task_creation():
    base = _result(TRIAGE_AI_HANDLE, should_create_task=False, confidence=0.4)
    out = et._apply_sender_rule(RULE_ALWAYS_TASK, base)
    assert out.category == TRIAGE_IMPORTANT_TASK
    assert out.should_create_task is True
    assert out.confidence >= 0.85


def test_rule_never_task_demotes_important_to_ai_handle():
    base = _result(TRIAGE_IMPORTANT_TASK, should_create_task=True)
    out = et._apply_sender_rule(RULE_NEVER_TASK, base)
    assert out.category == TRIAGE_AI_HANDLE
    assert out.should_create_task is False


def test_rule_ai_handle_demotes_unless_important_attachment():
    base = _result(TRIAGE_IMPORTANT_TASK, has_important_attachment=False)
    out = et._apply_sender_rule(RULE_AI_HANDLE, base)
    assert out.category == TRIAGE_AI_HANDLE
    base2 = _result(TRIAGE_IMPORTANT_TASK, has_important_attachment=True)
    out2 = et._apply_sender_rule(RULE_AI_HANDLE, base2)
    assert out2.category == TRIAGE_IMPORTANT_TASK   # safety floor


# ─── 4. Routing decisions ────────────────────────────────────────────────────


def test_routing_important_sender_creates_task():
    # Auto-create only happens for senders in the important list.
    r = _result(TRIAGE_IMPORTANT_TASK, confidence=0.9, should_create_task=True,
                requires_user_action=True)
    routing = decide_routing(r, sender_is_important=True)
    assert routing["action"] == "create_task"
    assert routing["notify"] is True


def test_routing_high_confidence_without_important_sender_is_suggestion():
    # High AI confidence alone must NOT auto-create a task — it becomes a
    # suggestion the user explicitly confirms.
    r = _result(TRIAGE_IMPORTANT_TASK, confidence=0.9, should_create_task=True,
                requires_user_action=True)
    routing = decide_routing(r)
    assert routing["action"] == "suggest"
    assert routing["suggestion_status"] == "needs_confirmation"


def test_routing_mid_confidence_becomes_suggestion():
    r = _result(TRIAGE_IMPORTANT_TASK, confidence=0.6, should_create_task=True,
                requires_user_action=True)
    routing = decide_routing(r)
    assert routing["action"] == "suggest"
    assert routing["suggestion_status"] == "needs_confirmation"


def test_routing_low_confidence_falls_to_ai_handle():
    r = _result(TRIAGE_IMPORTANT_TASK, confidence=0.4, should_create_task=False,
                requires_user_action=False, importance_score=20,
                should_notify_user=False)
    routing = decide_routing(r)
    assert routing["action"] == "ai_handle"
    assert routing["notify"] is False


def test_routing_ai_handle_no_notify_below_importance_floor():
    r = _result(TRIAGE_AI_HANDLE, importance_score=40, should_notify_user=True)
    routing = decide_routing(r)
    assert routing["action"] == "ai_handle"
    assert routing["notify"] is False    # 40 < default 65


def test_routing_ignore_is_silent():
    r = _result(TRIAGE_IGNORE, confidence=0.95, should_create_task=False,
                requires_user_action=False, should_notify_user=False)
    routing = decide_routing(r)
    assert routing["action"] == "ignore"
    assert routing["notify"] is False


# ─── 5. End-to-end triage with stubbed LLM ──────────────────────────────────


@pytest.mark.asyncio
async def test_triage_human_request_with_deadline(monkeypatch):
    _stub_llm(monkeypatch, {
        "category": "important_task", "confidence": 0.92, "importance_score": 85,
        "is_human_sender": True, "has_important_attachment": False,
        "requires_user_action": True, "should_create_task": True,
        "should_notify_user": True,
        "short_summary": "Просьба прислать договор сегодня.",
        "reasoning_short": "Прямая просьба + дедлайн.",
        "suggested_task_title": "Прислать договор",
        "suggested_priority": "high",
    })
    r = await triage_email(
        sender_email="ivan@partner.ru", sender_name="Иван",
        subject="Договор", body="Андрей, пришлите, пожалуйста, договор сегодня",
    )
    assert r.category == TRIAGE_IMPORTANT_TASK
    # Not in the important list → user must confirm; no silent task creation.
    assert decide_routing(r)["action"] == "suggest"
    # Same email from an important sender → auto-created.
    assert decide_routing(r, sender_is_important=True)["action"] == "create_task"


@pytest.mark.asyncio
async def test_triage_invoice_pdf_from_noreply_is_not_ignored(monkeypatch):
    """Bank invoice from noreply should NOT be silently ignored."""
    # The real LLM would return ai_handle here; we simulate that.
    _stub_llm(monkeypatch, {
        "category": "ai_handle", "confidence": 0.7, "importance_score": 75,
        "is_human_sender": False, "has_important_attachment": True,
        "requires_user_action": True, "should_create_task": False,
        "should_notify_user": True,
        "short_summary": "Счёт за май.",
        "reasoning_short": "Финансовый документ от банка.",
        "suggested_priority": "medium",
        "suggested_ai_action": "summarize",
    })
    r = await triage_email(
        sender_email="noreply@bank.ru", subject="Ваш счёт за май",
        body="Сумма к оплате 12345 ₽",
        attachments=[{"filename": "Счет_май.pdf", "mime": "application/pdf"}],
    )
    assert r.category in (TRIAGE_AI_HANDLE, TRIAGE_IMPORTANT_TASK)
    assert r.has_important_attachment is True


@pytest.mark.asyncio
async def test_triage_pure_newsletter_short_circuits(monkeypatch):
    """Should never even reach the LLM."""
    called = {"n": 0}
    async def _fake(**kw):
        called["n"] += 1
        return {"category": "important_task", "confidence": 0.99, "importance_score": 99}
    monkeypatch.setattr("services.email_triage.chat_json", _fake)

    r = await triage_email(
        sender_email="newsletter@brand.com",
        sender_name="Brand Newsletter",
        subject="Подборка скидок недели",
        body="Лучшие предложения месяца. unsubscribe ниже.",
        headers={"List-Unsubscribe": "<mailto:u@x>"},
    )
    assert r.category == TRIAGE_IGNORE
    assert called["n"] == 0   # LLM not called


@pytest.mark.asyncio
async def test_triage_low_confidence_becomes_ai_handle_not_task(monkeypatch):
    _stub_llm(monkeypatch, {
        "category": "important_task", "confidence": 0.4, "importance_score": 30,
        "is_human_sender": True, "has_important_attachment": False,
        "requires_user_action": False, "should_create_task": False,
        "should_notify_user": False,
        "short_summary": "Возможно требует ответа.",
        "reasoning_short": "Сомнительно.",
    })
    r = await triage_email(
        sender_email="someone@x.com", subject="Привет", body="Как дела?",
    )
    assert decide_routing(r)["action"] != "create_task"


@pytest.mark.asyncio
async def test_triage_attachment_keyword_promotes_floor(monkeypatch):
    """Even if LLM says 'ignore', a contract attachment forces ai_handle."""
    _stub_llm(monkeypatch, {
        "category": "ignore_or_marketing", "confidence": 0.6, "importance_score": 10,
        "should_create_task": False, "requires_user_action": False,
    })
    r = await triage_email(
        sender_email="x@y.com", subject="Документы",
        body="См. вложение",
        attachments=[{"filename": "Договор_аренды.pdf", "mime": "application/pdf"}],
    )
    assert r.category != TRIAGE_IGNORE


@pytest.mark.asyncio
async def test_triage_validation_failure_falls_back_safely(monkeypatch):
    """Garbled LLM output → safe ai_handle default, never a crash."""
    async def _fake(**kw):
        return {"category": "broken!!!", "confidence": "lots"}
    monkeypatch.setattr("services.email_triage.chat_json", _fake)
    r = await triage_email(
        sender_email="x@y.com", subject="Test", body="Text",
    )
    assert r.category == TRIAGE_AI_HANDLE
    assert r.confidence <= 0.5


# ─── 6. Telegram HTML escaping ──────────────────────────────────────────────


def test_html_escape_sanitizes_email_subject():
    """Subjects with <script> must not break Telegram parse_mode=HTML."""
    out = h("<script>alert('x')</script>")
    assert "<script>" not in out
    assert "&lt;script&gt;" in out


def test_html_escape_sanitizes_sender_name():
    out = h('Boss <hacker@evil> & "co"')
    assert "<hacker" not in out
    assert "&lt;hacker" in out


# ─── 7. Idempotency contract ────────────────────────────────────────────────


def test_external_message_uniqueness_constraint_exists():
    """Verify the model invariant the pipeline relies on."""
    from database.models import ExternalMessage
    constraint_names = {c.name for c in ExternalMessage.__table_args__ if hasattr(c, "name")}
    assert "uq_ext_account_extid" in constraint_names
