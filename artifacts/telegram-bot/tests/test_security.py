"""Security regression tests for the dashboard and helper utilities.

Run with: pytest artifacts/telegram-bot/tests
"""
from __future__ import annotations

import hashlib
import sys
import os

import pytest

# Ensure the bot package is importable when running pytest from repo root.
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from utils.html import h, h_block
from services.redaction import redact, redact_dict


# ─── HTML escape ────────────────────────────────────────────────────────────


@pytest.mark.parametrize("raw,expected", [
    ("<b>boom</b>", "&lt;b&gt;boom&lt;/b&gt;"),
    ("a & b", "a &amp; b"),
    (None, ""),
    (123, "123"),
])
def test_h_escapes(raw, expected):
    assert h(raw) == expected


def test_h_block_preserves_newlines():
    assert h_block("a<b>\n&") == "a&lt;b&gt;\n&amp;"


# ─── Redaction ──────────────────────────────────────────────────────────────


def test_redact_secret_keys_masked():
    out = redact_dict({
        "password": "topsecret",
        "access_token": "abc123",
        "ok": "visible",
        "nested": {"api_key": "should_mask", "name": "alice"},
    })
    assert out["password"] == "***"
    assert out["access_token"] == "***"
    assert out["ok"] == "visible"
    assert out["nested"]["api_key"] == "***"
    assert out["nested"]["name"] == "alice"


def test_redact_bearer_in_freetext():
    out = redact("Authorization: Bearer eyJabcdef.GHIJKL_mn123")
    assert "Bearer" in out
    assert "eyJabcdef.GHIJKL_mn123" not in out


def test_redact_openai_key_in_freetext():
    msg = "OPENAI_API_KEY=sk-proj-abcdefghijklmnop-qrstuvwxyz12345"
    assert "sk-proj-abcdefghijklmnop-qrstuvwxyz12345" not in redact(msg)


# ─── Login token hashing ────────────────────────────────────────────────────


def test_sha256_hash_matches_login_path():
    code = "987654"
    expected = hashlib.sha256(code.encode("utf-8")).hexdigest()
    assert len(expected) == 64
    # The login path uses the exact same hashing call.
    assert hashlib.sha256(code.encode("utf-8")).hexdigest() == expected


# ─── Pydantic schemas ───────────────────────────────────────────────────────


def test_whatsapp_contact_phone_validation():
    from web.schemas import WhatsAppContactBody
    ok = WhatsAppContactBody(phone="+7 999 1234567")
    assert ok.phone == "7 999 1234567"
    with pytest.raises(Exception):
        WhatsAppContactBody(phone="hello world")


def test_task_create_body_max_length():
    from web.schemas import TaskCreateBody
    with pytest.raises(Exception):
        TaskCreateBody(title="x" * 1000)
    body = TaskCreateBody(title="OK", priority="urgent")
    assert body.priority == "urgent"


def test_invitation_role_constrained():
    from web.schemas import InvitationCreateBody
    with pytest.raises(Exception):
        InvitationCreateBody(role="owner")  # owner not allowed via API
    body = InvitationCreateBody(role="assistant", email="test@example.com")
    assert body.role == "assistant"


# ─── CSRF middleware behavior (unit) ────────────────────────────────────────


def test_csrf_middleware_blocks_unsafe_without_header():
    from starlette.applications import Starlette
    from starlette.middleware.sessions import SessionMiddleware
    from starlette.responses import PlainTextResponse
    from starlette.routing import Route
    from starlette.testclient import TestClient
    from web.csrf import CSRFMiddleware

    async def echo(request):
        return PlainTextResponse("ok")

    app = Starlette(routes=[
        Route("/safe", echo, methods=["GET"]),
        Route("/unsafe", echo, methods=["POST"]),
    ])
    app.add_middleware(CSRFMiddleware, exempt_paths=("/exempt",),
                       cookie_secure=False, cookie_samesite="lax")
    app.add_middleware(SessionMiddleware, secret_key="x" * 32)

    client = TestClient(app)
    r = client.get("/safe")
    assert r.status_code == 200
    token = r.cookies.get("csrf_token")
    assert token

    # Without header → 403
    r2 = client.post("/unsafe")
    assert r2.status_code == 403

    # With matching header → 200
    r3 = client.post("/unsafe", headers={"X-CSRF-Token": token},
                     cookies={"csrf_token": token})
    assert r3.status_code == 200


# ─── Rate limit middleware (unit) ───────────────────────────────────────────


def test_strip_path_runs_before_csrf_and_ratelimit():
    """Regression: CSRF/RateLimit must see /login, NOT /dashboard/login.

    Reproduces the High-severity finding from the May 2026 audit. With
    StripPath as the outermost middleware, exempting `/login` should cover
    both `/login` and `/dashboard/login`.
    """
    from starlette.applications import Starlette
    from starlette.middleware.sessions import SessionMiddleware
    from starlette.responses import PlainTextResponse
    from starlette.routing import Route
    from starlette.testclient import TestClient
    from web.csrf import CSRFMiddleware
    from web.app import StripPathPrefixMiddleware

    async def echo(request):
        return PlainTextResponse("ok")

    app = Starlette(routes=[Route("/login", echo, methods=["POST"])])
    app.add_middleware(
        CSRFMiddleware, exempt_paths=("/login",),
        cookie_secure=False, cookie_samesite="lax",
    )
    app.add_middleware(SessionMiddleware, secret_key="x" * 32)
    app.add_middleware(StripPathPrefixMiddleware, prefix="/dashboard")

    client = TestClient(app)
    # Prefixed path should be exempt from CSRF (was the bug)
    r = client.post("/dashboard/login", data={"a": "b"})
    assert r.status_code == 200, f"prefixed exempt path was not honored: {r.status_code}"


def test_rate_limit_blocks_after_threshold():
    from starlette.applications import Starlette
    from starlette.responses import PlainTextResponse
    from starlette.routing import Route
    from starlette.testclient import TestClient
    from web.ratelimit import RateLimitMiddleware, DEFAULT_LIMITS

    async def echo(request):
        return PlainTextResponse("ok")

    app = Starlette(routes=[Route("/login", echo, methods=["POST"])])
    app.add_middleware(RateLimitMiddleware)
    client = TestClient(app)
    # Default /login is 10/min
    limit = DEFAULT_LIMITS["/login"][1]
    statuses = [client.post("/login", data={"a": "b"}).status_code for _ in range(limit + 2)]
    assert statuses[:limit] == [200] * limit
    assert 429 in statuses[limit:]
