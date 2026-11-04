#!/usr/bin/env bash
# Stands in for edge_host when the suite runs against Postgres (tests/run_suite_postgres.sh sets EDGE_BINARY to it).
# Every start gets a fresh schema, filled from a template SQLite that already has the tables, migrations and seeds,
# then execs the real binary so signals (SIGTERM drain) reach it directly.
set -euo pipefail
: "${PG_SUITE_REAL:?}" "${PG_SUITE_TEMPLATE:?}" "${PG_SUITE_DSN:?}" "${PG_PSQL:?}"
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# A test that picks the backend itself (to check how the edge refuses a bad one) talks to the real binary directly.
if [ -n "${METADATA_BACKEND:-}" ]; then exec "$PG_SUITE_REAL" "$@"; fi
# Nodes started from the same directory share one schema, like two nodes sharing one database.
if [ -s .pg_schema ]; then
  schema="$(cat .pg_schema)"
else
  schema="t_$$_$RANDOM"
  $PG_PSQL -qc "CREATE SCHEMA $schema" >/dev/null
  PG_SCHEMA="$schema" python3 "$here/../ops/pg_migrate.py" backfill --sqlite "$PG_SUITE_TEMPLATE" >/dev/null 2>&1
  echo "$schema" > .pg_schema   # the shim (tests/pgshim) finds the schema of this edge here
fi
export METADATA_BACKEND=postgres PG_DSN="$PG_SUITE_DSN" PG_SCHEMA="$schema"
exec "$PG_SUITE_REAL" "$@"
