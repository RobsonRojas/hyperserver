#!/usr/bin/env bash
# Consistent backup of the platform database (openspec: migrate-sqlite-to-postgres, 7.1).
# pg_dump reads one snapshot, so the dump is transactionally consistent while the platform keeps serving.
#   PG_DSN=postgresql://...  BACKUP_DIR=/var/backups/superserver  BACKUP_KEEP=7  ops/backup-postgres.sh
# Writes <BACKUP_DIR>/superserver-<UTC timestamp>.dump (custom format, compressed), prunes beyond BACKUP_KEEP (the newest
# one is never removed), and records the outcome for monitoring in <BACKUP_DIR>/backup.prom.
set -euo pipefail
: "${PG_DSN:?set PG_DSN to the Postgres connection string}"
: "${BACKUP_DIR:=/var/backups/superserver}"
: "${BACKUP_KEEP:=7}"
PG_DUMP="${PG_DUMP:-pg_dump}"   # may be a wrapper command
mkdir -p "$BACKUP_DIR"
prom="$BACKUP_DIR/backup.prom"

record() {  # record <ok 0|1> <message>
  printf '# TYPE superserver_backup_last_success gauge\nsuperserver_backup_last_success %s\n# TYPE superserver_backup_last_run_timestamp_seconds gauge\nsuperserver_backup_last_run_timestamp_seconds %s\n' \
    "$1" "$(date +%s)" > "$prom.tmp" && mv "$prom.tmp" "$prom"
  [ "$1" = 1 ] && echo "$2" || echo "$2" >&2
}

stamp="$(date -u +%Y%m%dT%H%M%SZ)"
file="$BACKUP_DIR/superserver-$stamp.dump"
# The dump goes to stdout so PG_DUMP may be any wrapper (for example `docker exec -i <container> pg_dump`).
if ! $PG_DUMP --dbname="$PG_DSN" --format=custom --no-owner > "$file.partial" 2>"$BACKUP_DIR/last-error.log"; then
  rm -f "$file.partial"
  record 0 "backup FAILED: $(tail -n 1 "$BACKUP_DIR/last-error.log")"
  exit 1
fi
mv "$file.partial" "$file"     # a half-written dump never has the final name

# Retention: newest BACKUP_KEEP dumps stay, at least one always.
keep=$(( BACKUP_KEEP < 1 ? 1 : BACKUP_KEEP ))
ls -1t "$BACKUP_DIR"/superserver-*.dump 2>/dev/null | tail -n +$((keep + 1)) | xargs -r rm -f
record 1 "backup created: $file"
