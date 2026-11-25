#!/usr/bin/env sh
set -eu

backup_file="${1:?usage: RESTORE_DATABASE_URL=postgresql://... ./scripts/restore-postgres-test.sh backup.dump}"
: "${RESTORE_DATABASE_URL:?Set RESTORE_DATABASE_URL to a separate, empty test database}"
if [ ! -f "$backup_file" ]; then
  echo "Backup file not found: $backup_file" >&2
  exit 1
fi
if [ -n "${DATABASE_URL:-}" ] && [ "$RESTORE_DATABASE_URL" = "$DATABASE_URL" ]; then
  echo "Refusing to restore into DATABASE_URL. Use a separate test database." >&2
  exit 1
fi
pg_restore --exit-on-error --no-owner --dbname="$RESTORE_DATABASE_URL" "$backup_file"
echo "Restore completed into the separate test database."
