#!/bin/sh
set -e

: "${BACKUP_DIR:=/var/backups/superserver}"
: "${BACKUP_KEEP:=7}"
: "${DB_PATH:=hosting_admin.sqlite}"

mkdir -p "$BACKUP_DIR"

# Find DB path if relative (prefer current dir)
if [ ! -f "$DB_PATH" ]; then
  # try common locations
  for cand in ./hosting_admin.sqlite edge-host/hosting_admin.sqlite hosting_admin.sqlite; do
    if [ -f "$cand" ]; then
      DB_PATH="$cand"
      break
    fi
  done
fi

if [ ! -f "$DB_PATH" ]; then
  echo "database not found: $DB_PATH" >&2
  exit 1
fi

TIMESTAMP=$(date +%Y%m%d-%H%M%S)
BACKUP_FILE="$BACKUP_DIR/hosting_admin-$TIMESTAMP.sqlite"

# Online consistent backup
sqlite3 "$DB_PATH" ".backup '$BACKUP_FILE'"

# Retention: keep newest $BACKUP_KEEP plus prune older; ensure at least keep
ls -1t "$BACKUP_DIR"/hosting_admin-*.sqlite 2>/dev/null | tail -n +$((BACKUP_KEEP + 1)) | xargs -r rm -f

echo "backup created: $BACKUP_FILE"
