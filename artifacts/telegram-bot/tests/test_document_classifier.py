"""Document classifier + persistence tests."""
import os
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")
os.environ.setdefault("SESSION_SECRET", "x" * 32)

import pytest

from database import AsyncSessionLocal
from database.models import (
    DOC_CONTRACT, DOC_INVOICE, DOC_ACT, DOC_REPORT, DOC_PRESENTATION,
    DOC_SCAN, DOC_ARCHIVE, DOC_OTHER, DOC_UNKNOWN,
    DOCSTATUS_NEEDS_ACTION, DOCSTATUS_NEW,
)
from services.document_service import (
    classify_document_type, needs_action, create_document_from_attachment,
    task_title_for_document,
)
from services.user_service import get_or_create_user
from tests.conftest import make_tg_user


@pytest.mark.parametrize("name,mime,expected", [
    ("Договор_аренды.pdf", "application/pdf", DOC_CONTRACT),
    ("contract_v3.docx", None, DOC_CONTRACT),
    ("invoice_2026_05.pdf", "application/pdf", DOC_INVOICE),
    ("Счёт-фактура №42.pdf", "application/pdf", DOC_INVOICE),
    ("Акт сверки.pdf", "application/pdf", DOC_ACT),
    ("Q2_report.xlsx", None, DOC_REPORT),
    ("Презентация_продукта.pptx", None, DOC_PRESENTATION),
    ("scan_001.jpg", "image/jpeg", DOC_SCAN),
    ("photo.png", "image/png", DOC_SCAN),
    ("archive.zip", "application/zip", DOC_ARCHIVE),
    ("notes.txt", "text/plain", DOC_OTHER),
    ("weird.unknownext", None, DOC_UNKNOWN),
    ("", None, DOC_UNKNOWN),
])
def test_classify(name, mime, expected):
    assert classify_document_type(name, mime) == expected


def test_needs_action():
    assert needs_action(DOC_CONTRACT) is True
    assert needs_action(DOC_INVOICE) is True
    assert needs_action(DOC_ACT) is True
    assert needs_action(DOC_REPORT) is False


def test_task_title_for_document_actionable_only():
    class _D:
        document_type = DOC_INVOICE
        filename = "invoice.pdf"
    assert "счёт" in (task_title_for_document(_D()) or "").lower()
    _D.document_type = DOC_REPORT
    assert task_title_for_document(_D()) is None


async def test_create_document_idempotent():
    async with AsyncSessionLocal() as s:
        user = await get_or_create_user(s, make_tg_user(900_001, "docsuser"))
    async with AsyncSessionLocal() as s:
        d1 = await create_document_from_attachment(
            s, user, filename="Договор_X.pdf", mime_type="application/pdf",
            source="email", source_message_id="msg-1",
        )
        d2 = await create_document_from_attachment(
            s, user, filename="Договор_X.pdf", mime_type="application/pdf",
            source="email", source_message_id="msg-1",
        )
        assert d1.id == d2.id
        assert d1.document_type == DOC_CONTRACT
        assert d1.status == DOCSTATUS_NEEDS_ACTION


async def test_create_document_non_actionable_status_new():
    async with AsyncSessionLocal() as s:
        user = await get_or_create_user(s, make_tg_user(900_002, "docsuser2"))
    async with AsyncSessionLocal() as s:
        d = await create_document_from_attachment(
            s, user, filename="Q2_report.xlsx", source="email",
            source_message_id="msg-2",
        )
        assert d.document_type == DOC_REPORT
        assert d.status == DOCSTATUS_NEW
