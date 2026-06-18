#!/usr/bin/env bash
# Production launcher: Web dashboard only (Telegram bot disabled).
# To re-enable the bot, uncomment the two lines below marked BOT.
# Web dashboard binds to $PORT (Replit deployment provides it).
set -e
cd "$(dirname "$0")"

PORT="${PORT:-5000}"

# BOT: Start Telegram bot in background
# python3.11 main.py &
# BOT_PID=$!

# Start web dashboard in foreground (so Replit autoscale/vm can see the port)
exec python3.11 -m uvicorn web.app:app --host 0.0.0.0 --port "$PORT"
