"""
Idempotent additive migration for the multi-tenant extension.

Cross-database (SQLite + PostgreSQL):
- Uses SQLAlchemy's `inspect` to introspect tables/columns instead of
  PRAGMA / sqlite_master.
- ALTER TABLE … ADD COLUMN syntax is supported by both engines for the
  simple types we use here.

Order:
1. Backup the SQLite file once before schema changes (no-op for Postgres).
2. ALTER TABLE … ADD COLUMN for every new column on every existing table
   (skipped if the column already exists).
3. Backfill: ensure every legacy User has a personal Workspace (Owner role)
   and that every domain row carries a `workspace_id`.
"""

from __future__ import annotations

import logging
import os
import secrets
import shutil
import time
from datetime import datetime

from sqlalchemy import inspect, text
from sqlalchemy.ext.asyncio import AsyncEngine

from config import IS_POSTGRES
from database.models import (
    ROLE_OWNER, MEMBERSHIP_ACTIVE,
    VIS_PRIVATE, VIS_WORKSPACE,
)

logger = logging.getLogger(__name__)


# Column type aliases differ a bit between Postgres and SQLite.
def _coltype(generic: str) -> str:
    if IS_POSTGRES:
        return {
            "INTEGER": "INTEGER",
            "BOOLEAN": "BOOLEAN",
            "DATETIME": "TIMESTAMP",
            "VARCHAR(16)": "VARCHAR(16)",
            "VARCHAR(255)": "VARCHAR(255)",
            "VARCHAR(320)": "VARCHAR(320)",
        }.get(generic, generic)
    return generic


def _bool_default(default: str | None) -> str | None:
    """SQLite stores BOOLEAN as 0/1; Postgres needs TRUE/FALSE."""
    if default is None:
        return None
    if IS_POSTGRES:
        if default == "1":
            return "TRUE"
        if default == "0":
            return "FALSE"
    return default


# (table_name, column_name, generic_type, default_sql_literal_or_None)
NEW_COLUMNS: list[tuple[str, str, str, str | None]] = [
    ("users", "email", "VARCHAR(320)", None),
    ("users", "display_name", "VARCHAR(255)", None),
    ("users", "is_active", "BOOLEAN", "1"),
    ("users", "updated_at", "DATETIME", None),

    ("tasks", "workspace_id", "INTEGER", None),
    ("tasks", "created_by_user_id", "INTEGER", None),
    ("tasks", "visibility", "VARCHAR(16)", f"'{VIS_WORKSPACE}'"),

    ("habits", "workspace_id", "INTEGER", None),
    ("habits", "created_by_user_id", "INTEGER", None),
    ("habits", "visibility", "VARCHAR(16)", f"'{VIS_PRIVATE}'"),

    ("integration_accounts", "workspace_id", "INTEGER", None),
    ("integration_accounts", "visibility", "VARCHAR(16)", f"'{VIS_PRIVATE}'"),

    ("external_messages", "workspace_id", "INTEGER", None),
    ("external_messages", "visibility", "VARCHAR(16)", f"'{VIS_PRIVATE}'"),

    ("ai_suggestions", "workspace_id", "INTEGER", None),
    ("ai_suggestions", "visibility", "VARCHAR(16)", f"'{VIS_WORKSPACE}'"),

    ("notes", "workspace_id", "INTEGER", None),
    ("notes", "created_by_user_id", "INTEGER", None),
    ("notes", "visibility", "VARCHAR(16)", f"'{VIS_PRIVATE}'"),

    ("whatsapp_messages", "workspace_id", "INTEGER", None),
    ("whatsapp_messages", "visibility", "VARCHAR(16)", f"'{VIS_PRIVATE}'"),
    # WhatsApp Business extension columns (additive)
    ("whatsapp_messages", "integration_account_id", "INTEGER", None),
    ("whatsapp_messages", "phone_number_id", "VARCHAR(64)", None),
    ("whatsapp_messages", "sender_phone", "VARCHAR(64)", None),
    ("whatsapp_messages", "sender_name", "VARCHAR(255)", None),
    ("whatsapp_messages", "wa_message_type", "VARCHAR(32)", None),
    ("whatsapp_messages", "media_url", "TEXT", None),
    ("whatsapp_messages", "media_mime", "VARCHAR(128)", None),
    ("whatsapp_messages", "is_outbound", "BOOLEAN", "0"),
    ("whatsapp_messages", "delivery_status", "VARCHAR(32)", None),
    ("whatsapp_messages", "error_text", "TEXT", None),
    ("whatsapp_messages", "suggestion_id", "INTEGER", None),

    ("sender_rules", "workspace_id", "INTEGER", None),

    # ── Phase 2 security: login token hashing + lifecycle metadata ──────────
    ("login_tokens", "code_hash", "VARCHAR(64)", None),
    ("login_tokens", "attempts", "INTEGER", "0"),
    ("login_tokens", "used_at", "DATETIME", None),

    # ── Phase 6: external message processing status (idempotency) ──────────
    ("external_messages", "process_status", "VARCHAR(16)", "'pending'"),
    ("external_messages", "process_attempts", "INTEGER", "0"),
    ("external_messages", "last_process_error", "TEXT", None),

    # ── Phase 8: reminder idempotency on tasks ─────────────────────────────
    ("tasks", "reminder_sent_at", "DATETIME", None),

    # ── Email triage (May 2026) — additive columns on external_messages ────
    ("external_messages", "triage_category", "VARCHAR(32)", None),
    ("external_messages", "triage_confidence", "FLOAT", None),
    ("external_messages", "triage_importance", "INTEGER", None),
    ("external_messages", "triage_summary", "TEXT", None),
    ("external_messages", "triage_reasoning", "TEXT", None),
    ("external_messages", "triage_action", "VARCHAR(32)", None),
    ("external_messages", "task_created_id", "INTEGER", None),
]


TABLES_WITH_WORKSPACE_FK: list[str] = [
    "tasks", "habits", "integration_accounts", "external_messages",
    "ai_suggestions", "notes", "whatsapp_messages", "sender_rules",
]


def _backup_db_once(db_path: str) -> None:
    if not db_path or not os.path.exists(db_path):
        return
    ts = int(time.time())
    backup = f"{db_path}.bak.multitenant.{ts}"
    if not os.path.exists(backup):
        try:
            shutil.copy2(db_path, backup)
            logger.info("DB backed up to %s", backup)
        except Exception as e:
            logger.warning("DB backup failed (%s); continuing", e)


async def run_migrations(engine: AsyncEngine, db_path: str | None = None) -> None:
    async with engine.begin() as conn:
        # Prevent concurrent migrations when bot + web both call init_db().
        # Postgres: cluster-wide advisory lock; SQLite: BEGIN already serializes.
        if IS_POSTGRES:
            await conn.execute(text("SELECT pg_advisory_xact_lock(727182634)"))
        def _introspect(sync_conn):
            insp = inspect(sync_conn)
            tables = set(insp.get_table_names())
            cols_per_table = {
                t: {c["name"] for c in insp.get_columns(t)} for t in tables
            }
            return tables, cols_per_table

        tables, cols_per_table = await conn.run_sync(_introspect)

        if "users" not in tables:
            return

        backup_done = False

        # ── 1. additive columns ──────────────────────────────────────────────
        for table, col, generic_type, default in NEW_COLUMNS:
            if table not in tables:
                continue
            cols = cols_per_table.get(table, set())
            if col in cols:
                continue
            if not backup_done and db_path:
                _backup_db_once(db_path)
                backup_done = True
            coltype = _coltype(generic_type)
            d = _bool_default(default) if generic_type == "BOOLEAN" else default
            default_sql = f" DEFAULT {d}" if d is not None else ""
            sql = f"ALTER TABLE {table} ADD COLUMN {col} {coltype}{default_sql}"
            logger.info("Migration: %s", sql)
            await conn.execute(text(sql))
            cols.add(col)

        # ── 2. ensure every existing user has a personal workspace + membership
        users = (await conn.execute(text(
            "SELECT id, COALESCE(first_name, username, 'User') FROM users"
        ))).fetchall()

        now = datetime.utcnow()
        true_lit = "TRUE" if IS_POSTGRES else "1"

        for uid, display in users:
            ws_row = (await conn.execute(text(
                f"SELECT id FROM workspaces WHERE owner_user_id = :uid AND is_personal = {true_lit} "
                f"ORDER BY id ASC LIMIT 1"
            ), {"uid": uid})).fetchone()

            if ws_row is None:
                slug = f"u{uid}-{secrets.token_hex(3)}"
                name = f"{display}'s workspace" if display else f"Workspace {uid}"
                await conn.execute(text(
                    "INSERT INTO workspaces (owner_user_id, name, slug, is_personal, created_at, updated_at) "
                    f"VALUES (:uid, :name, :slug, {true_lit}, :now, :now)"
                ), {"uid": uid, "name": name, "slug": slug, "now": now})
                ws_id = (await conn.execute(text(
                    f"SELECT id FROM workspaces WHERE owner_user_id = :uid AND is_personal = {true_lit}"
                ), {"uid": uid})).fetchone()[0]
                logger.info("Migration: created default workspace %s for user %s", ws_id, uid)
            else:
                ws_id = ws_row[0]

            mem = (await conn.execute(text(
                "SELECT id FROM workspace_members WHERE workspace_id = :ws AND user_id = :uid"
            ), {"ws": ws_id, "uid": uid})).fetchone()
            if mem is None:
                await conn.execute(text(
                    "INSERT INTO workspace_members "
                    "(workspace_id, user_id, role, status, joined_at, created_at, updated_at) "
                    "VALUES (:ws, :uid, :role, :status, :now, :now, :now)"
                ), {
                    "ws": ws_id, "uid": uid,
                    "role": ROLE_OWNER, "status": MEMBERSHIP_ACTIVE, "now": now,
                })

        # ── 3. backfill workspace_id on every domain table ───────────────────
        for table in TABLES_WITH_WORKSPACE_FK:
            if table not in tables:
                continue
            cols = cols_per_table.get(table, set())
            if "workspace_id" not in cols or "user_id" not in cols:
                continue
            await conn.execute(text(
                f"UPDATE {table} "
                f"SET workspace_id = ("
                f"  SELECT w.id FROM workspaces w "
                f"  WHERE w.owner_user_id = {table}.user_id AND w.is_personal = {true_lit} "
                f"  ORDER BY w.id ASC LIMIT 1"
                f") "
                f"WHERE workspace_id IS NULL"
            ))

        for table in ("tasks", "habits", "notes"):
            if table not in tables:
                continue
            cols = cols_per_table.get(table, set())
            if "created_by_user_id" in cols and "user_id" in cols:
                await conn.execute(text(
                    f"UPDATE {table} SET created_by_user_id = user_id "
                    f"WHERE created_by_user_id IS NULL"
                ))

        users_cols = cols_per_table.get("users", set())
        if "is_active" in users_cols:
            await conn.execute(text(
                f"UPDATE users SET is_active = {true_lit} WHERE is_active IS NULL"
            ))
        if "updated_at" in users_cols:
            await conn.execute(text(
                "UPDATE users SET updated_at = COALESCE(updated_at, created_at, :now) "
                "WHERE updated_at IS NULL"
            ), {"now": now})

    logger.info("Multi-tenant migration complete.")
