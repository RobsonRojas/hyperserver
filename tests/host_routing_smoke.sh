#!/bin/bash
# Smoke test for host-based surface routing (openspec: add-host-based-routing, 2.5).
# Usage: tests/host_routing_smoke.sh <edge_host binary>   (run from the repo root)
# Starts the edge in a scratch tree with HOST_ROUTING_ENFORCE=true and checks status codes per Host.
set -u
BIN=${1:?path to edge_host binary}
W=$(mktemp -d); trap 'pkill -P $PID 2>/dev/null; kill $PID 2>/dev/null; rm -rf "$W"' EXIT
ROOT=$PWD
mkdir -p "$W/edge-host" "$W/ai-landing-engine/output/site1.test"
cp "$BIN" "$W/edge-host/edge_host"
ln -s "$ROOT/edge-host/migrations" "$W/edge-host/migrations"
ln -s "$ROOT/edge-host/seeds" "$W/edge-host/seeds"
ln -s "$ROOT/admin-panel" "$W/admin-panel"
echo "<h1>site1</h1>" > "$W/ai-landing-engine/output/site1.test/index.html"
PORT=${PORT:-18081}
(cd "$W/edge-host" && EDGE_PORT=$PORT EDGE_BIND=127.0.0.1 EDGE_DEV_MODE=1 HOST_ROUTING_ENFORCE=true \
  LEGACY_PANEL_HOST=legacy.test ADMIN_USERNAME=root ADMIN_PASSWORD='x12345678Aa!' exec ./edge_host >"$W/log" 2>&1) &
PID=$!
for _ in $(seq 20); do curl -s -o /dev/null "http://127.0.0.1:$PORT/healthz" && break; sleep 0.3; done
fail=0
check() { # host path expected
  got=$(curl -s -o /dev/null -w '%{http_code}' -H "Host: $1" "http://127.0.0.1:$PORT$2")
  if [ "$got" != "$3" ]; then echo "FAIL $1 $2: expected $3, got $got"; fail=1; else echo "ok   $1 $2 -> $got"; fi
}
check admin.ideiasemacao.com.br /admin/ 200
check admin.ideiasemacao.com.br / 200
check usuario.ideiasemacao.com.br / 200
check usuario.ideiasemacao.com.br /api/admin/plans 404
check usuario.ideiasemacao.com.br /index.html 404
check admin.ideiasemacao.com.br /index.html 404
check site1.test /admin/ 404
check site1.test /api/me 404
check site1.test /site/site1.test/ 404
check site1.test / 200
check naoexiste.ideiasemacao.com.br / 404
check legacy.test /admin/ 302
exit $fail
