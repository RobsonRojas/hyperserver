#!/usr/bin/env bash
# Verifies the newest backup by restoring it into a temporary database and comparing every table's row count with
# the live database (openspec: migrate-sqlite-to-postgres, 7.2). Exit 0 = good, 1 = bad; the result is also written
# to <BACKUP_DIR>/verify.prom. A failure never touches the live database.
#   PG_DSN=<live, a postgresql:// URI>  PG_ADMIN_DSN=<a role that may CREATE/DROP DATABASE, same server>  ops/verify-backup-postgres.sh
#   PG_RESTORE and PSQL may be wrapper commands (for example `docker exec -i <container> pg_restore`); the dump is read from stdin.
set -euo pipefail
: "${PG_DSN:?set PG_DSN (the live database)}"
: "${PG_ADMIN_DSN:?set PG_ADMIN_DSN (a connection allowed to create and drop a scratch database)}"
: "${BACKUP_DIR:=/var/backups/superserver}"
PG_RESTORE="${PG_RESTORE:-pg_restore}"
PSQL="${PSQL:-psql}"
# Row counts may differ by what was written after the dump, so allow a tolerance for tables that change often.
: "${VERIFY_TOLERANCE:=0}"
prom="$BACKUP_DIR/verify.prom"
result() { printf '# TYPE superserver_backup_verify_ok gauge\nsuperserver_backup_verify_ok %s\n# TYPE superserver_backup_verify_timestamp_seconds gauge\nsuperserver_backup_verify_timestamp_seconds %s\n' "$1" "$(date +%s)" > "$prom"; }

latest="$(ls -1t "$BACKUP_DIR"/superserver-*.dump 2>/dev/null | head -n 1 || true)"
[ -n "$latest" ] || { result 0; echo "no backup found in $BACKUP_DIR" >&2; exit 1; }

scratch="verify_$(date +%s)_$$"
cleanup() { $PSQL "$PG_ADMIN_DSN" -qAt -c "DROP DATABASE IF EXISTS $scratch" >/dev/null 2>&1 || true; }
trap cleanup EXIT
$PSQL "$PG_ADMIN_DSN" -qAt -c "CREATE DATABASE $scratch"
# Same server, other database: swap the database name in the live DSN.
scratch_dsn="$(python3 - "$PG_DSN" "$scratch" <<'PY'
import sys, urllib.parse as u
dsn, name = sys.argv[1:3]
p = u.urlparse(dsn)
print(u.urlunparse(p._replace(path="/" + name)))
PY
)"
if ! $PG_RESTORE --dbname="$scratch_dsn" --no-owner < "$latest" 2>/tmp/verify-restore.$$.log; then
  result 0; echo "restore of $latest FAILED: $(tail -n 1 /tmp/verify-restore.$$.log)" >&2; rm -f /tmp/verify-restore.$$.log; exit 1
fi
rm -f /tmp/verify-restore.$$.log

counts() {  # counts <dsn>: "table count" for every ordinary table of the public schema
  $PSQL "$1" -qAt -F ' ' -c "SELECT relname, (xpath('/row/c/text()', query_to_xml(format('select count(*) as c from %I', relname), false, true, '')))[1]::text FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE c.relkind = 'r' AND n.nspname = 'public' ORDER BY 1"
}
live="$(counts "$PG_DSN")"
back="$(counts "$scratch_dsn")"
bad="$(join -a1 -a2 -e MISSING -o 0,1.2,2.2 <(echo "$live") <(echo "$back") | awk -v tol="$VERIFY_TOLERANCE" '$2 == "MISSING" || $3 == "MISSING" || ($2 - $3 > tol) || ($3 - $2 > tol)')"
if [ -n "$bad" ]; then
  result 0; echo "backup verification FAILED (table live backup):" >&2; echo "$bad" >&2; exit 1
fi
result 1
echo "backup verified: $latest ($(echo "$back" | wc -l) tables)"
