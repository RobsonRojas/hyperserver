#!/usr/bin/env bash
# Browser checks for the admin panel: create-site flow, content editor and password toggles.
# Needs: a built edge-host, Chrome/Chromium (CHROME_BIN), Node 22+ (global WebSocket).
# Starts its own edge host and Chrome, runs the checks, then stops both and removes the
# sites the run created under ai-landing-engine/output.
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
EDGE_BIN="$REPO/edge-host/edge_host"
CHROME_BIN="${CHROME_BIN:-google-chrome}"
WORK="$(mktemp -d)"
MARK="$WORK/.started"
touch "$MARK"

fail() { echo "ERROR: $1" >&2; rm -rf "$WORK"; exit 2; }
[ -x "$EDGE_BIN" ] || fail "edge_host not found at $EDGE_BIN (build edge-host first)"
command -v "$CHROME_BIN" >/dev/null || fail "Chrome not found (set CHROME_BIN)"
command -v node >/dev/null || fail "node not found"

cleanup() {
  [ -n "${CHROME_PID:-}" ] && kill "$CHROME_PID" 2>/dev/null
  [ -n "${EDGE_PID:-}" ] && kill "$EDGE_PID" 2>/dev/null
  # The edge runs several worker processes; stop all of them by working directory.
  for p in $(pgrep -x edge_host 2>/dev/null); do
    [ "$(readlink /proc/$p/cwd 2>/dev/null)" = "$WORK" ] && kill "$p" 2>/dev/null
  done
  find "$REPO/ai-landing-engine/output" -mindepth 1 -maxdepth 1 -type d -newer "$MARK" \
    ! -name '.*' -exec rm -rf {} + 2>/dev/null
  rm -rf "$WORK"
}
trap cleanup EXIT

EDGE_PORT="${BROWSER_TEST_EDGE_PORT:-18600}"
CDP_PORT="${BROWSER_TEST_CDP_PORT:-9500}"
(cd "$WORK" && EDGE_PORT="$EDGE_PORT" EDGE_DEV_MODE=1 DEPLOY_SECRET=browser-check \
  ADMIN_USERNAME=admin ADMIN_PASSWORD=browser-admin-pass REFERRALS_ENABLED=true AFFILIATES_ENABLED=true BADGE_ENABLED=true \
  CRM_MASTER_KEY=3333333333333333333333333333333333333333333333333333333333333333 CRM_DATA_DIR="$WORK/crm" \
  "$EDGE_BIN" > "$WORK/edge.log" 2>&1) &
EDGE_PID=$!
"$CHROME_BIN" --headless=new --no-sandbox --disable-gpu --remote-debugging-port="$CDP_PORT" \
  --user-data-dir="$WORK/profile" about:blank > "$WORK/chrome.log" 2>&1 &
CHROME_PID=$!
sleep 4

status=0
EDGE="http://127.0.0.1:$EDGE_PORT" CDP="http://127.0.0.1:$CDP_PORT" \
  node "$HERE/create_site_check.mjs" || status=1
EDGE="http://127.0.0.1:$EDGE_PORT" CDP="http://127.0.0.1:$CDP_PORT" \
  node "$HERE/content_editor_check.mjs" || status=1
EDGE="http://127.0.0.1:$EDGE_PORT" CDP="http://127.0.0.1:$CDP_PORT" \
  node "$HERE/password_toggle_check.mjs" || status=1
EDGE="http://127.0.0.1:$EDGE_PORT" CDP="http://127.0.0.1:$CDP_PORT" \
  node "$HERE/subscriptions_check.mjs" || status=1
EDGE="http://127.0.0.1:$EDGE_PORT" CDP="http://127.0.0.1:$CDP_PORT" \
  node "$HERE/tracking_check.mjs" || status=1
EDGE="http://127.0.0.1:$EDGE_PORT" CDP="http://127.0.0.1:$CDP_PORT" \
  node "$HERE/responsive_check.mjs" || status=1
EDGE="http://127.0.0.1:$EDGE_PORT" CDP="http://127.0.0.1:$CDP_PORT" \
  node "$HERE/crm_check.mjs" || status=1
EDGE="http://127.0.0.1:$EDGE_PORT" CDP="http://127.0.0.1:$CDP_PORT" \
  node "$HERE/a11y_check.mjs" || status=1
exit $status
