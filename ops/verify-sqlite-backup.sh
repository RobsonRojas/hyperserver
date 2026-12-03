#!/bin/sh
# Verifies the newest SQLite backup: integrity_check on the file and on a restored copy.
set -e
: "${BACKUP_DIR:=/var/backups/superserver}"
LATEST=$(ls -1t "$BACKUP_DIR"/hosting_admin-*.sqlite 2>/dev/null | head -n 1)
[ -n "$LATEST" ] || { echo "no backup found in $BACKUP_DIR" >&2; exit 1; }
[ "$(sqlite3 "$LATEST" 'PRAGMA integrity_check;' | tail -n 1)" = "ok" ] || { echo "integrity check failed: $LATEST" >&2; exit 1; }
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
sqlite3 "$LATEST" ".backup '$TMP/verify.sqlite'"
[ "$(sqlite3 "$TMP/verify.sqlite" 'PRAGMA integrity_check;' | tail -n 1)" = "ok" ] || { echo "restored copy failed: $LATEST" >&2; exit 1; }
echo "backup verified: $LATEST"
