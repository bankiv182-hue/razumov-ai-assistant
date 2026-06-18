---
name: Telegram bot runtime
description: Where/how the aiogram bot actually runs, and why bot changes can't be verified in dev.
---

The aiogram Telegram bot (artifacts/telegram-bot) has **no dev workflow** — `.replit` `[workflows]` does not start it. It runs ONLY in the published deployment via `start_prod.sh` (`python3.11 main.py &` long-polling + uvicorn dashboard). The dev workflow `Web Dashboard` runs only the FastAPI dashboard (uvicorn), not the bot.

**Why:** A single Telegram bot token can have only one active long-poller. Running the bot in dev would conflict with the production poller and drop/duplicate updates.

**How to apply:** Any change to bot handlers, services consumed by the bot, scheduler, or email/inbox triage cannot be tested by starting a dev workflow. Verify via unit tests (pytest, SQLite in-memory) and then Publish/deploy. After deploy, sanity-check with deployment logs (bot id appears on poll start) and ask the user to run `/tg_capture_status` and forward a test message.
