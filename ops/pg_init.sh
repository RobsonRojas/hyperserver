#!/usr/bin/env bash
# Creates the Postgres schema for a new deployment, once (openspec: plan-scale-out, 2.4).
#   1. runs the edge in --init-schema mode on a scratch SQLite directory: that applies every migration and seed
#      exactly as production does, so the result cannot drift from the code;
#   2. copies it into Postgres with ops/pg_migrate.py backfill, in one transaction under a global lock.
# Running it again, or from several nodes at once, is safe: the second run finds the marker table and stops.
# Needs PG_DSN (a libpq URI) and the psql client.
set -euo pipefail
: "${PG_DSN:?set PG_DSN to the Postgres connection string}"
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
app="${APP_DIR:-$(cd "$here/.." && pwd)}"
PSQL="${PSQL:-psql}"                # may be a wrapper command, e.g. `docker exec -i <container> psql`
export PG_PSQL="${PG_PSQL:-$PSQL}"
scratch="$(mktemp -d)"
trap 'rm -rf "$scratch"' EXIT

for i in $(seq 1 60); do
  $PSQL "$PG_DSN" -Atqc "select 1" >/dev/null 2>&1 && break
  [ "$i" = 60 ] && { echo "postgres did not answer" >&2; exit 1; }
  sleep 1
done

if $PSQL "$PG_DSN" -Atqc "select to_regclass('ss_sqlite_schema') is not null" | grep -qx t; then
  echo "schema already initialised"
  exit 0
fi

ln -s "$app/edge-host/migrations" "$scratch/migrations"
ln -s "$app/edge-host/seeds" "$scratch/seeds"
(cd "$scratch" && env -u METADATA_BACKEND "$app/edge-host/edge_host" --init-schema)
python3 "$here/pg_migrate.py" backfill --sqlite "$scratch/hosting_admin.sqlite"
python3 "$here/pg_migrate.py" verify --sqlite "$scratch/hosting_admin.sqlite"
