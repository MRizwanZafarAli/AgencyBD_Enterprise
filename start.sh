#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

PORT="${PORT:-8001}"
HOST="${HOST:-0.0.0.0}"
PY="${PYTHON_BIN:-/opt/anaconda3/bin/python3}"
if [ ! -x "$PY" ]; then
  PY="$(command -v python3)"
fi

if [ ! -f "$ROOT_DIR/.env" ]; then
  echo "First-run setup: creating .env and generating local secrets..."
  "$PY" scripts/generate_secrets.py
fi

# Auto-bootstrap local tier passwords on fresh clones (outside production) so devs can sign in right away
if [ "${AGENCYBD_ENV:-development}" != "production" ]; then
  PYTHONPATH=. "$PY" -c "
from database.db import init_db
from security import passwords
init_db()
if not passwords.any_set():
    raise SystemExit(42)
" || {
    if [ $? -eq 42 ]; then
      echo "First-run setup: initializing tier passwords -> data/initial_tier_passwords.json"
      PYTHONPATH=. "$PY" scripts/set_passwords.py --generate --out "$ROOT_DIR/data/initial_tier_passwords.json"
    fi
  }
fi

if [ "${1:-}" = "--dev" ]; then
  echo "Starting AgencyBD Enterprise in DEV mode (API :$PORT + Vite HMR :5173)..."
  lsof -ti ":$PORT" | xargs kill -9 2>/dev/null || true
  lsof -ti :5173 | xargs kill -9 2>/dev/null || true
  "$PY" -m uvicorn api:app --host "$HOST" --port "$PORT" &
  API_PID=$!
  trap 'kill $API_PID 2>/dev/null || true' EXIT
  cd "$ROOT_DIR/frontend"
  npm run dev -- --host "$HOST" --port 5173
  exit 0
fi

# Unified Production Mode: build frontend/dist if missing or --build passed, then serve everything on :$PORT
if [ "${1:-}" = "--build" ] || [ ! -f "$ROOT_DIR/frontend/dist/index.html" ]; then
  echo "Building unified frontend bundle (frontend/dist)..."
  (cd "$ROOT_DIR/frontend" && npm run build)
fi

echo "Starting unified AgencyBD Enterprise on http://localhost:$PORT ..."
lsof -ti ":$PORT" | xargs kill -9 2>/dev/null || true
exec "$PY" -m uvicorn api:app --host "$HOST" --port "$PORT"
