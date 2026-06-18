---
name: Bot test isolation
description: Shared in-memory SQLite across the pytest session — pitfalls and the assertion pattern that survives it.
---

The telegram-bot test suite (`tests/conftest.py`) forces `DATABASE_URL=sqlite+aiosqlite:///:memory:` and runs `init_db()` **once** at import. That single in-memory DB is shared across the entire pytest run, so rows accumulate across all test files.

**Consequences / rules:**
- Do NOT assert on global counts (e.g. "this user has exactly 0 tasks") for a "fresh" user — cross-test state can attribute rows to a reused id range and make assertions flaky in the full suite while passing solo. Instead measure a **per-user delta**: count before the action, count after, assert the difference.
- Do NOT test true concurrency with `asyncio.gather()` on this DB — single-connection in-memory SQLite serializes/interleaves unpredictably and corrupts shared session state, contaminating later tests. Use a deterministic sequential double-call to prove idempotency; rely on the atomic SQL guard (see idempotent-callback-claim) for real race safety. Validate genuine concurrency against Postgres if ever needed.

**Why:** A symptom of both pitfalls is a test that passes in isolation but fails (off-by-one counts) when run with the full suite.
