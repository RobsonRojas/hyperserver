#!/usr/bin/env bash
# Switch the live service back to a previous release, without rebuilding
# (openspec: add-auto-deploy-on-main).
#
#   ops/rollback.sh            # back to the release recorded by the last deploy
#   ops/rollback.sh <sha>      # to a specific release already on the server
#
# Rolls the CODE back. With Postgres the schema stays as the newer release left it: migrations are additive, so the
# previous release runs on it unchanged; a data change is never undone here (use the backups, ops/backup-postgres.sh).
#
# Uses the same environment variables as deploy-release.sh (APP_ROOT, SERVICE,
# SYSTEMCTL, HEALTH_PORT, HEALTH_TIMEOUT).
set -euo pipefail

APP_ROOT="${APP_ROOT:-/opt/superserver}"
SERVICE="${SERVICE:-superserver-edge}"
SYSTEMCTL="${SYSTEMCTL:-sudo -n systemctl}"
HEALTH_TIMEOUT="${HEALTH_TIMEOUT:-30}"
RELEASES="$APP_ROOT/releases"
SHARED="$APP_ROOT/shared"
CURRENT="$APP_ROOT/current"
LOG="$SHARED/logs/deploy.log"

HEALTH_PORT="${HEALTH_PORT:-$( [ -f "$SHARED/deploy.conf" ] && grep -E '^HEALTH_PORT=' "$SHARED/deploy.conf" | cut -d= -f2 || true )}"
HEALTH_PORT="${HEALTH_PORT:-8080}"

log() { echo "[rollback] $*"; mkdir -p "$(dirname "$LOG")"; echo "$(date -Is) rollback $*" >> "$LOG"; }

if [ -n "${1:-}" ]; then
  if ! [[ "$1" =~ ^[0-9a-f]{7,40}$ ]]; then
    echo "usage: $0 [commit-sha]" >&2
    exit 64
  fi
  TARGET="$(cd "$RELEASES" && ls -d "$1"* 2>/dev/null | head -n 1 || true)"
  [ -n "$TARGET" ] || { echo "no release matching $1 on this server" >&2; exit 1; }
  TARGET="$RELEASES/$TARGET"
else
  [ -f "$SHARED/state/previous" ] || { echo "no previous release recorded" >&2; exit 1; }
  TARGET="$(cat "$SHARED/state/previous")"
fi
[ -d "$TARGET" ] || { echo "release directory missing: $TARGET" >&2; exit 1; }

PREV_ACTIVE=""
[ -L "$CURRENT" ] && PREV_ACTIVE="$(readlink "$CURRENT")"

log "switching live service to $(basename "$TARGET") (was ${PREV_ACTIVE:-none})"
$SYSTEMCTL stop "$SERVICE" || true
ln -sfn "$TARGET" "$CURRENT.tmp"
mv -T "$CURRENT.tmp" "$CURRENT"
$SYSTEMCTL start "$SERVICE"

deadline=$(( $(date +%s) + HEALTH_TIMEOUT ))
while [ "$(date +%s)" -lt "$deadline" ]; do
  if [ "$(curl -fsS --max-time 2 "http://127.0.0.1:$HEALTH_PORT/healthz" 2>/dev/null || true)" = "ok" ]; then
    log "OK: live on $(basename "$TARGET"), healthz ok"
    exit 0
  fi
  sleep 1
done
log "ROLLBACK FAILED: $(basename "$TARGET") is not answering /healthz; operator action needed"
exit 2
