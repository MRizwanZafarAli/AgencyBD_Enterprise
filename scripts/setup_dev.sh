#!/usr/bin/env bash
set -euo pipefail

# One-command developer bootstrap for AgencyBD_Enterprise.
# Safe to re-run: never overwrites existing .env secrets unless missing/placeholder.

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

PYTHON="${PYTHON_BIN:-python3}"
if ! command -v "$PYTHON" >/dev/null 2>&1; then
  PYTHON="/opt/anaconda3/bin/python3"
fi

OUT_FILE="${1:-/tmp/agencybd_tier_passwords.json}"

echo "[1/3] Ensuring .env and cryptographic secrets..."
"$PYTHON" scripts/generate_secrets.py

echo "[2/3] Initializing database schema..."
PYTHONPATH=. "$PYTHON" -c "from database.db import init_db; init_db()"

echo "[3/3] Generating temporary tier passwords -> $OUT_FILE (mode 0600)..."
PYTHONPATH=. "$PYTHON" scripts/set_passwords.py --generate --out "$OUT_FILE"

echo ""
echo "Done! Next steps:"
echo "  1. Start the server:  ./start.sh"
echo "  2. Open in browser:   http://localhost:8001  (do NOT use 127.0.0.1)"
echo "  3. Read your local tier passwords from: $OUT_FILE"
