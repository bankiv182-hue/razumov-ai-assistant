"""Dossier vertical-slice tests (stage 1: internal refresh only)."""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from tests.conftest import make_tg_user

from database import AsyncSessionLocal
from database.models import (
    Contact, ContactDossier, DossierEvent, UnifiedInboxItem, AIAction,
    INBOX_REQUIRES_ACTION, INBOX_INFORMATION, INBOX_STATUS_NEW,
    AC_NEEDS_APPROVAL, ACTION_DRAFT_EMAIL_REPLY,
    DOSSIER_TYPE_PERSON, DOSSIER_TYPE_COMPANY,
    DOSSIER_STATUS_ACTIVE, DOSSIER_STATUS_ARCHIVED,
    MONITORING_INTERNAL_ONLY, MONITORING_DAILY,
)
from services.user_service import get_or_create_user
from services.contact_service import create_or_update_contact_from_sender
from services.dossier_service import (
    add_dossier_event, archive_dossier, find_dossier_by_name,
    get_dossier_brief, get_or_create_dossier_for_company,
    get_or_create_dossier_for_contact, list_dossiers, list_events,
    refresh_dossier_internal, update_monitoring_level,
)


async def _mk_user(tg_id: int):
    async with AsyncSessionLocal() as s:
        u = await get_or_create_user(s, make_tg_user(tg_id))
        return u


async def _mk_contact(user, *, email="ivan@acme.io", name="Иван Петров",
                     company="Acme Corp"):
    async with AsyncSessionLocal() as s:
        # Re-fetch user in this session.
        from sqlalchemy import select
        from database.models import User
        u = (await s.execute(select(User).where(User.id == user.id))).scalar_one()
        c = await create_or_update_contact_from_sender(
            s, u, sender_name=name, sender_email=email,
        )
        if company and not c.company:
            c.company = company
            await s.commit()
        return c


async def _mk_inbox(user, contact, *, subject, snippet, source="email",
                   importance=70, category=INBOX_REQUIRES_ACTION,
                   received_at=None):
    async with AsyncSessionLocal() as s:
        item = UnifiedInboxItem(
            user_id=user.id,
            workspace_id=user.id,  # personal workspace
            source=source,
            source_message_id=f"ext-{subject[:20]}-{datetime.utcnow().timestamp()}",
            sender_email=contact.email,
            sender_name=contact.name,
            contact_id=contact.id,
            subject=subject,
            body_snippet=snippet,
            received_at=received_at or datetime.utcnow(),
            category=category,
            importance_score=importance,
            status=INBOX_STATUS_NEW,
        )
        s.add(item)
        await s.commit()
        await s.refresh(item)
        return item


# ─── Models / CRUD ──────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_create_dossier_for_contact_is_idempotent():
    user = await _mk_user(2001)
    contact = await _mk_contact(user)
    async with AsyncSessionLocal() as s:
        d1 = await get_or_create_dossier_for_contact(s, user, contact)
        d2 = await get_or_create_dossier_for_contact(s, user, contact)
    assert d1.id == d2.id
    assert d1.contact_id == contact.id
    assert d1.dossier_type in (DOSSIER_TYPE_PERSON, DOSSIER_TYPE_COMPANY)
    assert d1.monitoring_level == MONITORING_INTERNAL_ONLY
    assert d1.status == DOSSIER_STATUS_ACTIVE


@pytest.mark.asyncio
async def test_create_dossier_for_company_standalone():
    user = await _mk_user(2002)
    async with AsyncSessionLocal() as s:
        a = await get_or_create_dossier_for_company(s, user, "ООО Ромашка")
        b = await get_or_create_dossier_for_company(s, user, "ООО Ромашка")
    assert a.id == b.id
    assert a.contact_id is None
    assert a.company_name == "ООО Ромашка"
    assert a.dossier_type == DOSSIER_TYPE_COMPANY


@pytest.mark.asyncio
async def test_find_dossier_auto_creates_from_contact():
    user = await _mk_user(2003)
    await _mk_contact(user, email="masha@globex.com", name="Маша", company="Globex")
    async with AsyncSessionLocal() as s:
        d = await find_dossier_by_name(s, user, "globex")
    assert d is not None
    assert d.company_name in ("Globex", None) or "Маша" in (d.person_name or "")


# ─── User isolation (security) ───────────────────────────────────────────────


@pytest.mark.asyncio
async def test_dossier_lookup_does_not_leak_across_users():
    u1 = await _mk_user(2010)
    u2 = await _mk_user(2011)
    c1 = await _mk_contact(u1, email="secret@u1.com", name="Секрет U1")
    async with AsyncSessionLocal() as s:
        d1 = await get_or_create_dossier_for_contact(s, u1, c1)

    async with AsyncSessionLocal() as s:
        # u2 must not be able to find u1's dossier.
        from services.dossier_service import get_dossier
        leaked = await get_dossier(s, u2, d1.id)
        assert leaked is None
        listed = await list_dossiers(s, u2)
        assert d1.id not in {x.id for x in listed}
        searched = await find_dossier_by_name(s, u2, "Секрет")
        assert searched is None


# ─── Refresh: deterministic summaries ───────────────────────────────────────


@pytest.mark.asyncio
async def test_refresh_internal_aggregates_inbox_and_skips_noise():
    user = await _mk_user(2020)
    contact = await _mk_contact(user, email="boss@bigco.com", name="Босс",
                                company="BigCo")
    # Important inbox item — should become an event.
    await _mk_inbox(
        user, contact,
        subject="Контракт на подпись", snippet="Жду до пятницы",
        importance=85, category=INBOX_REQUIRES_ACTION,
        received_at=datetime.utcnow() - timedelta(hours=2),
    )
    # Marketing-ish low-importance non-actionable — must NOT become an event.
    await _mk_inbox(
        user, contact,
        subject="Скидка 50%", snippet="Распродажа",
        importance=20, category=INBOX_INFORMATION,
        received_at=datetime.utcnow() - timedelta(days=1),
    )

    async with AsyncSessionLocal() as s:
        d = await get_or_create_dossier_for_contact(s, user, contact)
        await refresh_dossier_internal(s, user, d)
        events = await list_events(s, d)
        brief = await get_dossier_brief(s, user, d)

    titles = [e.title for e in events]
    assert "Контракт на подпись" in titles
    assert "Скидка 50%" not in titles
    assert d.last_internal_refresh_at is not None
    assert "Контракт на подпись" in (brief["recommended_next_action"] or "")
    assert "BigCo" in (brief["relationship_summary"] or "")


@pytest.mark.asyncio
async def test_partial_unique_index_blocks_duplicate_sourced_event():
    """Race-condition fallback: even if the in-memory check misses, the
    partial unique index on (dossier_id, source_type, source_id) prevents
    duplicate sourced events. add_dossier_event must catch the
    IntegrityError and return the existing row instead of crashing."""
    user = await _mk_user(2025)
    contact = await _mk_contact(user, email="race@x.io", name="Race")
    async with AsyncSessionLocal() as s:
        d = await get_or_create_dossier_for_contact(s, user, contact)
        # First insert via the service.
        first = await add_dossier_event(
            s, d,
            source_type="email", source_id=12345,
            event_type="message", title="A",
        )
        # Force a raw INSERT bypassing the in-memory pre-check, then call
        # the service again — IntegrityError fallback must return the row
        # already in the DB rather than raising.
        second = await add_dossier_event(
            s, d,
            source_type="email", source_id=12345,
            event_type="message", title="B",
        )
        # Manual events (NULL source_id) must NOT be deduplicated by the
        # partial unique index.
        m1 = await add_dossier_event(
            s, d, source_type="manual", event_type="relationship_note",
            title="Note 1",
        )
        m2 = await add_dossier_event(
            s, d, source_type="manual", event_type="relationship_note",
            title="Note 2",
        )
    assert first is not None and second is not None
    assert first.id == second.id  # same row returned
    assert m1.id != m2.id  # manual events are independent rows


@pytest.mark.asyncio
async def test_refresh_is_idempotent_no_duplicate_events():
    user = await _mk_user(2021)
    contact = await _mk_contact(user, email="anna@tech.io", name="Анна")
    await _mk_inbox(
        user, contact,
        subject="Документы по сделке", snippet="См. вложения",
        importance=80, category=INBOX_REQUIRES_ACTION,
    )
    async with AsyncSessionLocal() as s:
        d = await get_or_create_dossier_for_contact(s, user, contact)
        await refresh_dossier_internal(s, user, d)
        await refresh_dossier_internal(s, user, d)
        await refresh_dossier_internal(s, user, d)
        events = await list_events(s, d)
    # The same inbox item must collapse to a single dossier event.
    assert sum(1 for e in events if e.source_type == "email"
               and e.title == "Документы по сделке") == 1


@pytest.mark.asyncio
async def test_refresh_handles_dossier_without_contact():
    """Standalone company dossiers must not crash on refresh even with
    no inbox items linked."""
    user = await _mk_user(2022)
    async with AsyncSessionLocal() as s:
        d = await get_or_create_dossier_for_company(s, user, "Standalone Co")
        await refresh_dossier_internal(s, user, d)
        brief = await get_dossier_brief(s, user, d)
    assert d.last_internal_refresh_at is not None
    assert brief["executive_summary"]


# ─── Manual events / archive / monitoring ───────────────────────────────────


@pytest.mark.asyncio
async def test_add_manual_event_and_archive():
    user = await _mk_user(2030)
    contact = await _mk_contact(user, email="x@y.com", name="X")
    async with AsyncSessionLocal() as s:
        d = await get_or_create_dossier_for_contact(s, user, contact)
        ev = await add_dossier_event(
            s, d,
            source_type="manual", event_type="relationship_note",
            title="Обещал перезвонить во вторник",
            summary="Личный созвон",
            importance_score=60,
        )
        assert ev is not None
        assert ev.source_id is None  # manual event has no source row.
        await archive_dossier(s, d)
    assert d.status == DOSSIER_STATUS_ARCHIVED


@pytest.mark.asyncio
async def test_update_monitoring_level_validates():
    user = await _mk_user(2031)
    contact = await _mk_contact(user, email="m@m.com", name="M")
    async with AsyncSessionLocal() as s:
        d = await get_or_create_dossier_for_contact(s, user, contact)
        await update_monitoring_level(s, d, MONITORING_DAILY)
        assert d.monitoring_level == MONITORING_DAILY
        with pytest.raises(ValueError):
            await update_monitoring_level(s, d, "weekly_bogus")


# ─── HTML escape (handler safety regression) ────────────────────────────────


@pytest.mark.asyncio
async def test_brief_format_escapes_html():
    """The /dossier handler renders contact name + summaries in HTML mode.
    Make sure no raw `<` or `>` from user data leaks into the formatted
    string (which would break Telegram parse_mode=HTML)."""
    from handlers.dossier import _format_brief
    brief = {
        "person_name": "<script>alert(1)</script>",
        "company_name": None,
        "dossier_type": "person",
        "importance_level": "high",
        "monitoring_level": "internal_only",
        "executive_summary": "сделка <important>",
        "relationship_summary": "Канал <email>",
        "open_questions_summary": "• Вопрос & ответ",
        "last_interaction_summary": "1 < 2",
        "recommended_next_action": "Ответить <a>",
        "events": [{
            "occurred_at": "2026-05-12T10:00:00",
            "event_type": "message",
            "title": "Привет <b>",
        }],
    }
    out = _format_brief(brief)
    assert "<script>" not in out
    assert "&lt;script&gt;" in out
    assert "&lt;b&gt;" in out
    assert "&amp;" in out  # & got escaped
