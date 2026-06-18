---
name: Idempotent callback task creation
description: Race-safe pattern for "create a task from an inbox item on button press" across SQLite + Postgres.
---

Telegram inline-button callbacks can be delivered/double-tapped more than once. To create exactly one task from an inbox row:

1. Early-return if the row already has `task_id` (fast path, not sufficient alone).
2. `create_task(...)` (note: `services/task_service.create_task` commits internally).
3. **Atomic claim:** `UPDATE UnifiedInboxItem SET task_id=:tid WHERE id=:id AND task_id IS NULL`. A single guarded UPDATE statement is atomic on both SQLite and Postgres.
4. If `result.rowcount == 0`, a concurrent press already won → `session.delete(task)`, commit, answer "already created".

**Why:** A non-atomic read-then-create (`if item.task_id: return` … create … then set `item.task_id`) lets two concurrent callbacks both pass the guard and create duplicate tasks. The conditional UPDATE makes the link the single source of truth.

**Hard rule reminder:** tasks from forwarded Telegram messages are created ONLY by explicit user action (this button), never auto-created.
