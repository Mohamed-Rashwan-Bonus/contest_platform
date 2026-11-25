#!/usr/bin/env bash
# Contest Platform - production server (Linux / macOS) using waitress + whitenoise
set -euo pipefail
cd "$(dirname "$0")"

if [ ! -x .venv/bin/python ]; then
  echo "[ERROR] .venv not found. Run ./run.sh once first to set up the project." >&2
  exit 1
fi

# shellcheck disable=SC1091
source .venv/bin/activate
export PYTHONUTF8=1 PYTHONIOENCODING=utf-8

export DEBUG="${DEBUG:-0}"
export ALLOWED_HOSTS="${ALLOWED_HOSTS:-localhost,127.0.0.1}"
export ALLOW_SQLITE_PRODUCTION="${ALLOW_SQLITE_PRODUCTION:-1}"
export PORT="${PORT:-8000}"

if [ -z "${SECRET_KEY:-}" ]; then
  if [ ! -f .secret_key ]; then
    echo "Generating a random SECRET_KEY into .secret_key ..."
    python -c "import secrets, pathlib; pathlib.Path('.secret_key').write_text(secrets.token_urlsafe(48), encoding='utf-8')"
  fi
  SECRET_KEY="$(cat .secret_key)"
  export SECRET_KEY
fi

echo "Applying migrations ..."
python manage.py migrate --noinput

echo "Collecting static files ..."
python manage.py collectstatic --noinput

echo
echo "Serving on http://0.0.0.0:${PORT}/   (DEBUG=0, ALLOWED_HOSTS=${ALLOWED_HOSTS})"
echo "Stop with Ctrl+C"
echo
exec waitress-serve --listen="0.0.0.0:${PORT}" --threads=8 contest.wsgi:application
