# Workspace

## Overview

pnpm workspace monorepo using TypeScript + Python Telegram AI Bot.

## Stack

- **Monorepo tool**: pnpm workspaces
- **Node.js version**: 24
- **Package manager**: pnpm
- **TypeScript version**: 5.9
- **API framework**: Express 5
- **Database**: PostgreSQL + Drizzle ORM (Node), PostgreSQL + SQLAlchemy/asyncpg (Python bot; SQLite fallback for local dev)
- **Validation**: Zod (`zod/v4`), `drizzle-zod`
- **API codegen**: Orval (from OpenAPI spec)
- **Build**: esbuild (CJS bundle)

## Telegram AI Bot + Web Dashboard

Located at `artifacts/telegram-bot/`. A full-featured Telegram AI productivity assistant with a SaaS-style web dashboard sharing the same database (Replit PostgreSQL in prod via `DATABASE_URL`; SQLite fallback for local dev) and service layer.

### Features
- **Task Management**: Natural-language task creation via AI parser (OpenAI), priorities, deadlines, categories
- **Habits**: Streak tracking, daily completions, analytics
- **AI Director**: Tells user what to do right now with prioritized advice
- **AI Day Planner**: Builds structured 09:00–18:00 day plan
- **AI Weekly Strategist**: Focuses/risks/task distribution for the week
- **Smart Notifications**: APScheduler sends AI-driven notifications every 30 min (avoids spam)
- **Analytics**: Completion rates, categories, priority breakdown
- **Auto-postpone**: Overdue tasks auto-tracked every hour

### Architecture
```
artifacts/telegram-bot/
├── main.py               # Entry point, bot setup, scheduler
├── config.py             # Environment config
├── requirements.txt      # Python dependencies
├── database/             # SQLAlchemy models + engine (SQLite)
│   ├── models.py         # User, Task, Habit, HabitCompletion
│   └── engine.py         # Async SQLite engine
├── handlers/             # aiogram routers
│   ├── start.py          # /start, main menu
│   ├── tasks.py          # /add, /list, task CRUD
│   ├── habits.py         # /habit, /done_habit
│   └── ai_handlers.py    # /director, /plan, /week, /stats
├── services/             # Business logic
│   ├── user_service.py
│   ├── task_service.py
│   ├── habit_service.py
│   ├── analytics_service.py
│   ├── ai_service.py     # OpenAI integration
│   └── scheduler_service.py # APScheduler background jobs
├── utils/                # Formatters, keyboards
│   ├── formatters.py
│   └── keyboards.py
└── web/                  # FastAPI + Jinja2 SaaS dashboard
    ├── app.py            # FastAPI app entry, sessions, lifespan
    ├── auth.py           # Telegram-ID session auth
    ├── api.py            # JSON API: /api/tasks, /api/habits, /api/analytics, /api/dashboard/summary, /api/strategy/current, /api/plan/today
    ├── pages.py          # HTML page routes
    └── templates/        # Jinja2 templates (Tailwind CDN + Chart.js)
        ├── base.html, login.html
        └── dashboard.html, tasks.html, calendar.html, habits.html, analytics.html, strategy.html
```

### Web Dashboard
- **URL**: served on port 5000 by workflow `Web Dashboard` (uvicorn).
- **Auth**: enter your Telegram ID on `/login`. The bot's `/start` reply now shows your ID. Session cookie via `SESSION_SECRET`.
- **Pages**: `/dashboard`, `/tasks`, `/calendar`, `/habits`, `/analytics`, `/strategy`.
- **Reuses existing services** — no logic duplication, same database, all existing data preserved.
- **Bot keeps running independently** in workflow `Telegram AI Bot`. Both processes safely share Postgres (or SQLite locally). Migrations are guarded with a Postgres advisory lock to avoid races on dual-process startup.

### Bot Commands
- `/start` — Start bot & show menu
- `/add` — Add task via AI parser
- `/list` — View task list
- `/plan` — AI day plan
- `/director` — AI director advice
- `/stats` — Analytics
- `/habit` — Add habit
- `/done_habit` — Mark habit done
- `/week` — Weekly strategy

### Required Secrets
- `TELEGRAM_BOT_TOKEN` — from @BotFather
- `OPENAI_API_KEY` — from platform.openai.com
- `SESSION_SECRET` — used by web dashboard for signed session cookies

### Python Dependencies
- aiogram 3.13.1
- openai 1.51.2
- httpx 0.27.2 (pinned for openai compat)
- SQLAlchemy 2.0.36 + aiosqlite
- APScheduler 3.10.4
- python-dotenv
- fastapi 0.115.5 + uvicorn 0.32.1
- jinja2 3.1.4 + itsdangerous 2.2.0 + python-multipart

## Key Commands

- `pnpm run typecheck` — full typecheck across all packages
- `pnpm run build` — typecheck + build all packages
- `pnpm --filter @workspace/api-spec run codegen` — regenerate API hooks and Zod schemas from OpenAPI spec
- `pnpm --filter @workspace/db run push` — push DB schema changes (dev only)
- `pnpm --filter @workspace/api-server run dev` — run API server locally

See the `pnpm-workspace` skill for workspace structure, TypeScript setup, and package details.

## Inbox Intelligence (Apr 2026)
Added Gmail / Yandex Mail / Google Calendar integrations with AI-driven suggestion workflow:
- DB models: `IntegrationAccount`, `ExternalMessage`, `AISuggestion`, `SenderRule`.
- Credentials stored Fernet-encrypted (key derived from SESSION_SECRET; hard-fails on dev default).
- AI pipeline: fetched messages → `analyze_email_for_actions` / `analyze_event_for_prep` → AISuggestion.
- Suggestion lifecycle: `suggested_by_ai` (parked) → `needs_confirmation` (≥0.55 confidence OR important sender) → `created` (real Task) / `rejected`.
- Sender memory: per-user important / ignored rules influence routing and notifications.
- Scheduler: `sync_inbox_sources` every 10 min, `notify_inbox_suggestions` every 60 min. Per-account asyncio.Lock prevents duplicate processing; transient fetch errors don't disable the account, only auth errors do.
- Telegram commands: `/inbox`, `/review`, `/important_senders`, `/ignored_senders`, `/sender_rules`, `/mark_important`, `/mark_ignore`, `/unmark_sender`. Inline buttons: `sg:confirm|reject|imp|ign`.
- Web pages: `/inbox`, `/review`, `/senders`, `/calendar-insights`, `/integrations`. API: `/api/suggestions`, `/api/senders`, `/api/integrations`, `/api/calendar/insights`.
- Existing 11 tasks + 1 user preserved via non-destructive `create_all`. DB backup at `bot_data.db.bak.1776715977`.

## Mobile (Expo) — Apr 2026
- Expo artifact at `artifacts/mobile/`, registered with `previewPath = "/"` so the Expo dev domain root serves the Metro bundle (root-relative `<script src="/node_modules/...">` would otherwise be intercepted by another artifact).
- API artifact (`artifacts/api-server`) moved to `previewPath = "/dashboard/"` to free the root for Expo. Production deploy at `a-razumov-assist.replit.app` is unaffected (deployment runs `start_prod.sh` and serves at root). Dev preview of the FastAPI dashboard now requires path-prefix awareness in FastAPI to be fully usable.
- Mobile auth uses cookie session: `POST {baseUrl}/login` form-encoded → parses Set-Cookie → stores in AsyncStorage and sends as `Cookie` header. `baseUrl` defaults to `https://a-razumov-assist.replit.app` and is editable in Settings.
- Native fetch has no CORS so Expo Go / native builds talk to prod backend directly. Web preview shows CORS errors against prod — informational only.

## Email Triage (May 2026)
Stop summarising every email; route by intent.

- New module `services/email_triage.py` with strict Pydantic v2 contract
  `EmailTriageResult`, cheap heuristics (list-unsubscribe / noreply /
  attachment kind / action keywords) and a structured-output LLM call via
  `services/llm.chat_json`. Marketing mail short-circuits the LLM entirely.
- Sender rules extended: `important` / `ignored` (existing) + new
  `always_task` / `never_task` / `ai_handle`. Safety floor: emails with
  important attachments (PDF/DOCX/XLSX/etc, by extension OR MIME — empty
  filenames count) are NEVER silently ignored.
- ExternalMessage gains additive nullable columns: `triage_category`,
  `triage_confidence`, `triage_importance`, `triage_summary`,
  `triage_reasoning`, `triage_action`, `task_created_id` (FK→tasks).
- Routing in `inbox_pipeline.analyze_and_suggest`:
  - `important_task` & confidence ≥ 0.75 & requires_user_action →
    auto-create Task + audit `AISuggestion(SUGG_CREATED)` + Telegram nudge
    "📧 Важное письмо → создана задача".
  - `important_task` & 0.55–0.75 → `SUGG_NEEDS_CONFIRM` (user reviews).
  - `ai_handle` → silent `SUGG_SUGGESTED` (parked); notify only if
    importance ≥ 65.
  - `ignore_or_marketing` → triage stored on ExternalMessage, no
    suggestion, no notification.
- Idempotency: per-account `asyncio.Lock`, `external_messages`
  `uq_ext_account_extid` unique constraint, double-check on
  `em.task_created_id` with row re-read before task creation.
- All Telegram strings escaped via `utils.html.h` (HTML parse mode safe).
- Telegram commands: `/email_triage` (stats), `/email_review`
  (mail-only review queue), `/email_rules` (list rules grouped by type).
- Tests: `tests/test_email_triage.py` — 23 cases covering Pydantic
  validation, sender-rule overrides, routing decisions, attachment
  safety, marketing short-circuit, LLM-stubbed end-to-end paths and
  HTML escape regression. `pytest.ini` sets `asyncio_mode=auto`.

## Multi-Tenant Workspaces (Apr 2026)
The single-user system was extended to a multi-user workspace platform without
breaking existing data.

### New schema (additive — no drops/renames)
- New tables: `workspaces`, `workspace_members`, `invitations`.
- New nullable columns on existing tables: `workspace_id`, `created_by_user_id`,
  `visibility` (where applicable). Users gain `email`, `display_name`,
  `is_active`, `updated_at`.
- Roles: `owner`, `assistant`, `member`, `viewer` (constants in
  `database/models.py`).
- Visibility: `private`, `workspace`, `role_limited` (private = creator-only;
  workspace = all members; role_limited reserved for future ACL).
- Default visibility per table: tasks/AI suggestions = `workspace`; notes,
  habits, integrations, external messages, WhatsApp messages = `private`.

### Migration
- `database/migration.py` runs on every startup after `Base.metadata.create_all`.
- Idempotent: ALTER TABLE ADD COLUMN only when the column is missing.
- Auto-backs up `bot_data.db` before the first column change
  (`bot_data.db.bak.multitenant.<unix-ts>`).
- Backfills a personal workspace + Owner membership for every legacy user and
  fills `workspace_id` on every domain row.

### Services
- `services/permissions.py` — RBAC matrix (`can(action, role)`),
  `can_view_record(...)`, action constants (e.g. `A_TASK_CREATE`, `A_WS_INVITE`).
- `services/workspace_service.py` — workspace + membership + invitation CRUD,
  `accept_invitation`, `resolve_active_workspace` (used by the auth dependency).
- `services/user_service.py` `get_or_create_user` now also ensures a personal
  workspace for new users (idempotent for existing ones).

### Web auth & API
- `web/auth.py` — added `AuthContext` (user + workspace + membership),
  `require_context` dependency, and a `require_permission(action)` factory
  that returns 403 on missing permissions.
- Active workspace is held in the session under `workspace_id`; defaults to
  the user's personal workspace.
- New endpoints (all under `/api`):
  - `GET /me`, `GET /me/workspaces`, `POST /me/active_workspace`
  - `GET/PATCH /workspaces/current`
  - `GET /workspaces/current/members`, `PATCH/DELETE .../members/{id}`
  - `GET/POST /workspaces/current/invitations`, `DELETE .../{id}`
  - `POST /invitations/accept` (any logged-in user with a valid token)

### Dashboard
- New page `/team` (template `web/templates/team.html`) — invite assistants,
  list/revoke pending invitations, change member roles, remove members.
- Sidebar nav has a new "Команда" entry.

### Backwards compatibility
- All pre-existing `/api/tasks`, `/api/notes`, `/api/habits`, etc. endpoints
  filter by `user_id` exactly as before. Because every legacy user is the sole
  owner of their default workspace, results are unchanged. Workspace-scoped
  filtering will be layered in incrementally as additional members get
  invited.
