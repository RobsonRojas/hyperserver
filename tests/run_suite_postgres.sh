#!/usr/bin/env bash
# Runs the Python suite with the edge on Postgres (openspec: plan-scale-out, 2.2/5.2).
#   PG_PSQL="docker exec -i some-postgres psql -U postgres -d db" PG_SUITE_DSN="postgresql://..." tests/run_suite_postgres.sh [unittest args]
# Tests that open hosting_admin.sqlite directly are redirected to the edge's Postgres schema by tests/pgshim.
set -euo pipefail
cd "$(dirname "$0")/.."
: "${PG_PSQL:?set PG_PSQL}" "${PG_SUITE_DSN:?set PG_SUITE_DSN}"
started_at="$(date +%s)"   # epoch: docker --since reads a bare timestamp as local time, not UTC
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
real="$PWD/edge-host/edge_host"
mkdir -p "$tmp/tpl" && ln -s "$PWD/edge-host/migrations" "$tmp/tpl/migrations" && ln -s "$PWD/edge-host/seeds" "$tmp/tpl/seeds"
(cd "$tmp/tpl" && env -u METADATA_BACKEND "$real" --init-schema >/dev/null)
export PG_SUITE_REAL="$real" PG_SUITE_TEMPLATE="$tmp/tpl/hosting_admin.sqlite" PG_PSQL PG_SUITE_DSN
export EDGE_BINARY="$PWD/tests/pg_edge_wrapper.sh"
export PYTHONPATH="$PWD/tests/pgshim${PYTHONPATH:+:$PYTHONPATH}"
[ $# -eq 0 ] && set -- discover -s tests
python3 -m unittest "$@" 2>&1 || status=$?
$PG_PSQL -Atc "SELECT 'DROP SCHEMA ' || schema_name || ' CASCADE;' FROM information_schema.schemata WHERE schema_name LIKE 't\_%'" | $PG_PSQL -q >/dev/null 2>&1 || true
# The server log shows SQL errors that a passing test can hide (the code may swallow them).
if [ -n "${PG_LOG_CMD:-}" ]; then
  PG_LOG_CMD="${PG_LOG_CMD//@SINCE@/$started_at}" "$PWD/tests/pg_log_gate.sh" || status=$?
fi
exit "${status:-0}"
