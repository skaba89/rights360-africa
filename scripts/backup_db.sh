#!/usr/bin/env bash
# Database backup script for Rights360 Africa (PostgreSQL).
#
# Dumps the rights360 database with pg_dump (migration user, who has schema
# read access), gzip-compresses it, verifies the archive, and enforces a
# retention policy (keep the last N backups). Referenced from
# docs/OPERATIONS.md + docs/RUNBOOK.md (INC-1 recovery + scheduled backups).
#
# Usage:
#   scripts/backup_db.sh                       # uses env, default retention 14
#   BACKUP_DIR=/var/backups BACKUP_RETENTION=30 scripts/backup_db.sh
#
# Required env:
#   POSTGRES_PASSWORD   password for the 'rights360' (migration) user
# Optional env:
#   POSTGRES_HOST       default 'db'
#   BACKUP_DIR          default /tmp/rights360-backups
#   BACKUP_RETENTION    default 14 (number of archives to keep)
#
# Exit codes:
#   0  backup created + verified + retention applied
#   1  pg_dump failed, archive empty, or gzip integrity check failed
#   2  missing configuration (POSTGRES_PASSWORD) or pg_dump not installed
set -euo pipefail

DB_HOST="${POSTGRES_HOST:-db}"
DB_NAME="rights360"
DB_USER="rights360"
DB_PASSWORD="${POSTGRES_PASSWORD:?POSTGRES_PASSWORD is required (set it in the environment)}"
BACKUP_DIR="${BACKUP_DIR:-/tmp/rights360-backups}"
RETENTION="${BACKUP_RETENTION:-14}"
TIMESTAMP="$(date -u +%Y%m%dT%H%M%SZ)"
FILE="$BACKUP_DIR/rights360-$TIMESTAMP.sql.gz"

if ! command -v pg_dump >/dev/null 2>&1; then
  echo "✗ pg_dump not installed (apt-get install -y postgresql-client)" >&2
  exit 2
fi

mkdir -p "$BACKUP_DIR"

echo "▸ backing up $DB_USER@$DB_HOST/$DB_NAME -> $FILE"

# --no-owner --no-privileges: portable across environments (restored under the
# target role/privileges rather than the source's). Fails fast if pg_dump
# cannot connect (exit non-zero -> set -e propagates).
if ! PGPASSWORD="$DB_PASSWORD" pg_dump -h "$DB_HOST" -U "$DB_USER" -d "$DB_NAME" \
        --no-owner --no-privileges --clean --if-exists 2>/tmp/backup_db.err | gzip > "$FILE"; then
  echo "✗ pg_dump failed:" >&2
  cat /tmp/backup_db.err >&2
  rm -f "$FILE"
  exit 1
fi

# --- verify the archive ---
if [ ! -s "$FILE" ]; then
  echo "✗ backup file is empty: $FILE" >&2
  exit 1
fi
if ! gzip -t "$FILE" 2>/dev/null; then
  echo "✗ gzip integrity check failed: $FILE" >&2
  exit 1
fi

SIZE="$(du -h "$FILE" | cut -f1)"
echo "✓ backup OK ($SIZE) -> $FILE"

# --- retention: keep the last $RETENTION archives, delete older ---
shopt -s nullglob
archives=("$BACKUP_DIR"/rights360-*.sql.gz)
# sort by modification time, newest first
newest_first=($(ls -1t "${archives[@]}" 2>/dev/null))
total=${#newest_first[@]}
if [ "$total" -gt "$RETENTION" ]; then
  removed=0
  for old in "${newest_first[@]:$RETENTION}"; do
    rm -f "$old"
    removed=$((removed + 1))
  done
  echo "✓ retention: kept $RETENTION, removed $removed old archive(s)"
else
  echo "✓ retention: $total archive(s) (<= $RETENTION kept, none removed)"
fi

echo "✓ done"
exit 0
