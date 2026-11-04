#!/usr/bin/env bash
# Fails when the Postgres server log shows an ERROR the tests did not provoke on purpose (openspec:
# migrate-sqlite-to-postgres, 2.3). A passing test can hide a SQL error the code swallows; the server log cannot.
#   PG_LOG_CMD="docker logs --since @SINCE@ some-postgres" tests/run_suite_postgres.sh   (@SINCE@ = start of the run, epoch)
#   PG_LOG_CMD="docker logs --since 1700000000 some-postgres" tests/pg_log_gate.sh        (standalone)
# Expected errors are listed in tests/pg_log_allow.txt (one regular expression per line).
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
: "${PG_LOG_CMD:?set PG_LOG_CMD to the command that prints the Postgres server log}"
unexpected="$($PG_LOG_CMD 2>&1 | grep -E "ERROR:|FATAL:|PANIC:" | grep -Evf "$here/pg_log_allow.txt" || true)"
if [ -n "$unexpected" ]; then
  echo "unexpected Postgres errors:" >&2
  echo "$unexpected" | sed -E 's/^[0-9: .A-Z-]+\[[0-9]+\] //' | sort | uniq -c | sort -rn | head -30 >&2
  exit 1
fi
echo "postgres log: no unexpected errors"
