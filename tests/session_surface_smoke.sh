#!/bin/bash
# Smoke test for session tokens bound to a surface (openspec: add-host-based-routing, 4.1-4.3).
# Usage: tests/session_surface_smoke.sh <edge_host binary>   (run from the repo root)
set -u
BIN=${1:?path to edge_host binary}
W=$(mktemp -d); trap 'pkill -P $PID 2>/dev/null; kill $PID 2>/dev/null; rm -rf "$W"' EXIT
ROOT=$PWD; PORT=${PORT:-18083}; BASE=http://127.0.0.1:$PORT
mkdir -p "$W/edge-host" "$W/ai-landing-engine/output"
cp "$BIN" "$W/edge-host/edge_host"
ln -s "$ROOT/edge-host/migrations" "$W/edge-host/migrations"; ln -s "$ROOT/edge-host/seeds" "$W/edge-host/seeds"
ln -s "$ROOT/admin-panel" "$W/admin-panel"
start() { (cd "$W/edge-host" && EDGE_PORT=$PORT EDGE_BIND=127.0.0.1 EDGE_DEV_MODE=1 HOST_ROUTING_ENFORCE=$1 \
  ADMIN_USERNAME=root ADMIN_PASSWORD='x12345678Aa!' exec ./edge_host >"$W/log" 2>&1) &
  PID=$!; for _ in $(seq 20); do curl -s -o /dev/null "$BASE/healthz" && break; sleep 0.3; done; }
ADMIN=admin.ideiasemacao.com.br; USER=usuario.ideiasemacao.com.br
fail=0
expect() { if [ "$2" != "$3" ]; then echo "FAIL $1: expected $3, got $2"; fail=1; else echo "ok   $1 -> $2"; fi; }
post() { curl -s -H "Host: $1" -H "Content-Type: application/json" -X POST "$BASE$2" -d "$3"; }
tok() { python3 -c 'import json,sys; print(json.load(sys.stdin).get("token",""))'; }
me() { curl -s -o /dev/null -w '%{http_code}' -H "Host: $1" -H "Authorization: Bearer $2" "$BASE/api/me"; }

start true
post $USER /api/register '{"username":"carol","password":"Passw0rd-carol!","email":"c@x.test","consent":true}' >/dev/null
UT=$(post $USER /api/login '{"username":"carol","password":"Passw0rd-carol!"}' | tok)
AT=$(post $ADMIN /api/login '{"username":"root","password":"x12345678Aa!"}' | tok)
expect "user token on user host" "$(me $USER "$UT")" 200
expect "admin token on admin host" "$(me $ADMIN "$AT")" 200
expect "admin token on user host" "$(me $USER "$AT")" 401
expect "user token on admin host" "$(me $ADMIN "$UT")" 401
expect "token on a site host is not authenticated" "$(me site1.test "$UT")" 404

# Token issued before surface binding (no surface recorded) stays valid until it expires.
python3 - "$W/edge-host/hosting_admin.sqlite" <<'PY'
import sqlite3, sys
c = sqlite3.connect(sys.argv[1]); c.execute("update sessions set surface=''"); c.commit()
PY
expect "legacy token on user host" "$(me $USER "$UT")" 200
expect "legacy token on admin host" "$(me $ADMIN "$UT")" 200

# Enforcement off: tokens are neither bound nor checked.
pkill -P $PID 2>/dev/null; kill $PID 2>/dev/null; sleep 1
start false
T2=$(post $USER /api/login '{"username":"carol","password":"Passw0rd-carol!"}' | tok)
expect "enforcement off, any host" "$(me $ADMIN "$T2")" 200
exit $fail
