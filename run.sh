#!/usr/bin/env bash
# Contest Platform - one command local development (Linux / macOS)
set -euo pipefail
cd "$(dirname "$0")"

echo "================================================"
echo "  Contest Platform  -  local development"
echo "================================================"

PY="${PYTHON:-python3}"
if ! command -v "$PY" >/dev/null 2>&1; then
  echo "[ERROR] python3 not found. Install Python 3.10+ and retry." >&2
  exit 1
fi
if ! "$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)'; then
  echo "[ERROR] Python 3.10+ is required (found $("$PY" -V 2>&1))." >&2
  exit 1
fi

if [ ! -x .venv/bin/python ]; then
  echo "[1/4] Creating virtual environment .venv ..."
  "$PY" -m venv .venv
else
  echo "[1/4] Virtual environment .venv found."
fi

# shellcheck disable=SC1091
source .venv/bin/activate
export PYTHONUTF8=1 PYTHONIOENCODING=utf-8

if [ ! -f .venv/.deps-ok ]; then
  echo "[2/4] Installing dependencies ..."
  python -m pip install --upgrade pip
  python -m pip install -r requirements.txt
  touch .venv/.deps-ok
else
  echo "[2/4] Dependencies already installed."
fi

echo "[3/4] Applying database migrations ..."
python manage.py migrate --noinput

if ! python manage.py shell -c "from django.contrib.auth import get_user_model as g; raise SystemExit(0 if g().objects.filter(is_superuser=True).exists() else 1)" >/dev/null 2>&1; then
  echo
  echo "No admin account yet - create one now for /dashboard/ and /admin/"
  python manage.py createsuperuser
fi

echo "[4/4] Starting development server ..."
echo
echo "  Contesters : http://localhost:8000/"
echo "  Dashboard  : http://localhost:8000/dashboard/"
echo "  Admin      : http://localhost:8000/admin/"
echo "  Stop       : Ctrl+C"
echo
exec python manage.py runserver 0.0.0.0:8000
