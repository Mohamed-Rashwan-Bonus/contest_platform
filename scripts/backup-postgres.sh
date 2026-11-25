#!/usr/bin/env sh
set -eu

backup_dir="${BACKUP_DIR:-./backups}"
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$backup_dir"
umask 077

if [ -n "${DATABASE_URL:-}" ]; then
  pg_dump --format=custom --no-owner --dbname="$DATABASE_URL" > "$backup_dir/contest-$stamp.dump"
else
  docker compose exec -T db pg_dump -U contest --format=custom contest > "$backup_dir/contest-$stamp.dump"
fi

echo "Created $backup_dir/contest-$stamp.dump"
