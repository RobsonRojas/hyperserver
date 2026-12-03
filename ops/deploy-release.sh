#!/usr/bin/env bash
# Deploy one commit to production as a versioned release (openspec: add-auto-deploy-on-main).
#
#   ops/deploy-release.sh <sha>
#
# Layout (APP_ROOT, default /opt/superserver):
#   releases/<sha>/   edge-host/edge_host, ai-landing-engine/, admin-panel/, migrations, seeds
#   shared/           hosting_admin.sqlite, output/ (generated sites), logs/, state/
#   current           symlink to the active release
#
# Order: build -> stage release -> candidate boot on HEALTH_PORT+1 (runs the migrations
# against the shared database without touching the live service) -> [Postgres: database step]
# -> switch -> health check -> rollback to the previous release if the switch fails.
#
# The script never reads or writes /etc/superserver/edge.env. With SQLite it never writes the
# database itself. The candidate runs with a minimal environment (no secrets): it only
# proves that the release boots and answers /healthz.
#
# Postgres (openspec: migrate-sqlite-to-postgres, 8.2). Set DB_BACKEND=postgres in shared/deploy.conf and put the
# connection string of a role allowed to change the schema (not the runtime role) in shared/pg-migrate.dsn, mode 0600.
# The candidate then boots in a throwaway directory (it proves the binary and the migration files, and never touches
# the real database). The database step checks that Postgres answers, creates the schema if the database is empty
# (ops/pg_init.sh) and applies the pending migrations once, under a global lock (ops/pg_migrate.py migrate).
# Migrations are additive, so the release that is serving keeps working while the new one is prepared. If this step
# fails the deploy stops before the switch and the live service is untouched.
set -euo pipefail

SHA="${1:-}"
if ! [[ "$SHA" =~ ^[0-9a-f]{7,40}$ ]]; then
  echo "usage: $0 <commit-sha>" >&2
  exit 64
fi

HERE="$(cd "$(dirname "$0")" && pwd)"
SOURCE_DIR="${SOURCE_DIR:-$(cd "$HERE/.." && pwd)}"
APP_ROOT="${APP_ROOT:-/opt/superserver}"
SERVICE="${SERVICE:-superserver-edge}"
SYSTEMCTL="${SYSTEMCTL:-sudo -n systemctl}"
HEALTH_TIMEOUT="${HEALTH_TIMEOUT:-30}"
KEEP="${KEEP:-5}"
SKIP_BUILD="${SKIP_BUILD:-0}"

RELEASES="$APP_ROOT/releases"
SHARED="$APP_ROOT/shared"
CURRENT="$APP_ROOT/current"
STATE="$SHARED/state"
LOG="$SHARED/logs/deploy.log"

log() {
  echo "[deploy $SHA] $*"
  mkdir -p "$(dirname "$LOG")"
  echo "$(date -Is) $SHA $*" >> "$LOG"
  # Under GitHub Actions, the same line goes to the job summary.
  if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then echo "- $*" >> "$GITHUB_STEP_SUMMARY"; fi
}

# Public health port of the live service. Kept in a plain config file, not in edge.env.
HEALTH_PORT="${HEALTH_PORT:-$( [ -f "$SHARED/deploy.conf" ] && grep -E '^HEALTH_PORT=' "$SHARED/deploy.conf" | cut -d= -f2 || true )}"
HEALTH_PORT="${HEALTH_PORT:-8080}"
CANDIDATE_PORT=$((HEALTH_PORT + 1))
DB_BACKEND="${DB_BACKEND:-$( [ -f "$SHARED/deploy.conf" ] && grep -E '^DB_BACKEND=' "$SHARED/deploy.conf" | cut -d= -f2 || true )}"
DB_BACKEND="${DB_BACKEND:-sqlite}"
PG_MIGRATE_DSN_FILE="${PG_MIGRATE_DSN_FILE:-$SHARED/pg-migrate.dsn}"
PSQL="${PSQL:-psql}"

healthy() { # healthy <port> <timeout-seconds>
  local port="$1" deadline=$(( $(date +%s) + $2 ))
  while [ "$(date +%s)" -lt "$deadline" ]; do
    if [ "$(curl -fsS --max-time 2 "http://127.0.0.1:$port/healthz" 2>/dev/null || true)" = "ok" ]; then
      return 0
    fi
    sleep 1
  done
  return 1
}

mkdir -p "$RELEASES" "$SHARED/output" "$SHARED/logs" "$STATE"

# 1) Build the edge host from the source tree (skipped in tests with SKIP_BUILD=1).
if [ "$SKIP_BUILD" != "1" ]; then
  log "building edge-host (Release)"
  (cd "$SOURCE_DIR/edge-host" && cmake -DCMAKE_BUILD_TYPE=Release . >/dev/null && make -j"$(nproc)" >/dev/null)
fi

# 2) Stage the release. An existing directory for the same commit is replaced.
TARGET="$RELEASES/$SHA"
STAGING="$TARGET.staging"
rm -rf "$STAGING"
mkdir -p "$STAGING/edge-host"
cp "$SOURCE_DIR/edge-host/edge_host" "$STAGING/edge-host/edge_host"
# Optional brotli helper: the engine writes .br variants when it is present.
[ -f "$SOURCE_DIR/edge-host/brotli_compress" ] && cp "$SOURCE_DIR/edge-host/brotli_compress" "$STAGING/edge-host/brotli_compress" || true
cp -r "$SOURCE_DIR/edge-host/migrations" "$STAGING/edge-host/migrations"
cp -r "$SOURCE_DIR/edge-host/seeds" "$STAGING/edge-host/seeds"
# The Postgres tooling travels with the release (only needed, and checked, when DB_BACKEND=postgres), and so does the AI health check
# that `setup-and-deploy.sh verify` runs (check-llm.sh).
mkdir -p "$STAGING/ops"
for f in pg_migrate.py pg_init.sh check-llm.sh; do [ -f "$SOURCE_DIR/ops/$f" ] && cp "$SOURCE_DIR/ops/$f" "$STAGING/ops/$f" || true; done
cp -r "$SOURCE_DIR/admin-panel" "$STAGING/admin-panel"
cp -r "$SOURCE_DIR/ai-landing-engine" "$STAGING/ai-landing-engine"
rm -rf "$STAGING/ai-landing-engine/output"
find "$STAGING" -type d -name __pycache__ -prune -exec rm -rf {} +
# Generated sites, locks and previews live in shared storage so releases never own them.
ln -s "$SHARED/output" "$STAGING/ai-landing-engine/output"
rm -rf "$TARGET"
mv "$STAGING" "$TARGET"

# 3) Candidate: boot the new release on the candidate port with a minimal environment.
#    This runs the migrations on the shared database before the live service is touched.
log "starting candidate on port $CANDIDATE_PORT"
CAND_PID_FILE="$STATE/candidate.pid"
CAND_DIR="$SHARED"
if [ "$DB_BACKEND" = "postgres" ]; then
  # Never the real database: a throwaway directory, so the candidate's SQLite (and its migrations) are discarded.
  CAND_DIR="$SHARED/candidate-scratch"
  rm -rf "$CAND_DIR" && mkdir -p "$CAND_DIR"
fi
(cd "$CAND_DIR" && exec env -i PATH="$PATH" HOME="$HOME" EDGE_PORT="$CANDIDATE_PORT" EDGE_BIND=127.0.0.1 \
  setsid "$TARGET/edge-host/edge_host") > "$SHARED/logs/candidate.log" 2>&1 &
echo $! > "$CAND_PID_FILE"
stop_candidate() {
  local pid; pid="$(cat "$CAND_PID_FILE" 2>/dev/null || true)"
  [ -n "$pid" ] && kill -- "-$pid" 2>/dev/null || true
  [ -n "$pid" ] && kill "$pid" 2>/dev/null || true
  rm -f "$CAND_PID_FILE"
}
if ! healthy "$CANDIDATE_PORT" "$HEALTH_TIMEOUT"; then
  stop_candidate
  rm -rf "$TARGET"
  log "FAILED: candidate did not answer /healthz; live service untouched"
  exit 1
fi
stop_candidate
[ "$CAND_DIR" != "$SHARED" ] && rm -rf "$CAND_DIR"
log "candidate healthy"

# 3b) Database step (Postgres). Everything here happens before the switch: a failure leaves the live service as it was.
if [ "$DB_BACKEND" = "postgres" ]; then
  if [ ! -r "$PG_MIGRATE_DSN_FILE" ]; then
    rm -rf "$TARGET"; log "FAILED: DB_BACKEND=postgres but $PG_MIGRATE_DSN_FILE is not readable; live service untouched"; exit 1
  fi
  DSN="$(cat "$PG_MIGRATE_DSN_FILE")"
  if ! $PSQL "$DSN" -Atqc "select 1" >/dev/null 2>&1; then
    rm -rf "$TARGET"; log "FAILED: Postgres does not answer; live service untouched"; exit 1
  fi
  if [ ! -x "$TARGET/ops/pg_init.sh" ] || [ ! -f "$TARGET/ops/pg_migrate.py" ]; then
    rm -rf "$TARGET"; log "FAILED: this release has no Postgres tooling (ops/pg_init.sh, ops/pg_migrate.py); live service untouched"; exit 1
  fi
  export PG_PSQL="${PG_PSQL:-$PSQL}"
  if ! PG_DSN="$DSN" APP_DIR="$TARGET" "$TARGET/ops/pg_init.sh" >> "$SHARED/logs/db-step.log" 2>&1; then
    rm -rf "$TARGET"; log "FAILED: schema creation failed (see logs/db-step.log); live service untouched"; exit 1
  fi
  if ! PG_DSN="$DSN" python3 "$TARGET/ops/pg_migrate.py" migrate --migrations "$TARGET/edge-host/migrations" \
        --seeds "$TARGET/edge-host/seeds" >> "$SHARED/logs/db-step.log" 2>&1; then
    rm -rf "$TARGET"; log "FAILED: pending migrations failed and were rolled back (see logs/db-step.log); live service untouched"; exit 1
  fi
  log "database step ok"
fi

# 4) Switch: record the previous release, stop, point current at the new one, start.
PREVIOUS=""
if [ -L "$CURRENT" ]; then PREVIOUS="$(readlink "$CURRENT")"; fi
[ -n "$PREVIOUS" ] && echo "$PREVIOUS" > "$STATE/previous"
log "previous release: ${PREVIOUS:-none}"

switch_to() { # switch_to <release-path-relative-or-absolute>
  $SYSTEMCTL stop "$SERVICE" || true
  ln -sfn "$1" "$CURRENT.tmp"
  mv -T "$CURRENT.tmp" "$CURRENT"
  $SYSTEMCTL start "$SERVICE"
}

log "switching live service to $SHA"
switch_to "$TARGET"
if healthy "$HEALTH_PORT" "$HEALTH_TIMEOUT"; then
  log "OK: live on $SHA, healthz ok"
else
  log "switch failed: /healthz not ok on $SHA; rolling back to ${PREVIOUS:-none}"
  if [ -n "$PREVIOUS" ] && [ -d "$PREVIOUS" ]; then
    switch_to "$PREVIOUS"
    if healthy "$HEALTH_PORT" "$HEALTH_TIMEOUT"; then
      log "rolled back: live on previous release, healthz ok"
    else
      log "ROLLBACK FAILED: live service is not answering /healthz; operator action needed"
    fi
  else
    log "no previous release to roll back to; operator action needed"
  fi
  exit 2
fi

# 5) Retention: keep the newest $KEEP releases, always including current and previous.
ACTIVE="$(basename "$(readlink "$CURRENT")")"
KEEP_PREV="$(basename "${PREVIOUS:-none}")"
i=0
for dir in $(ls -1t "$RELEASES" 2>/dev/null); do
  i=$((i + 1))
  [ "$i" -le "$KEEP" ] && continue
  [ "$dir" = "$ACTIVE" ] && continue
  [ "$dir" = "$KEEP_PREV" ] && continue
  rm -rf "$RELEASES/$dir"
done
