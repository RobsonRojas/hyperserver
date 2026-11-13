#!/usr/bin/env bash
# End to end: TLS -> Caddy -> pseo-hostd over a Unix socket (openspec: add-pseo-wasm-platform, 5.2 to 5.4).
# Needs: ctest build dir with pseo and pseo-hostd (arg 1), and pseo/tools/fetch_caddy.sh run.
# Exit 77 = skipped.
set -uo pipefail
BUILD=${1:?usage: e2e_edge.sh BUILD_DIR}
HERE="$(cd "$(dirname "$0")/.." && pwd)"; REPO="$(cd "$HERE/.." && pwd)"
CADDY="$HERE/third_party/caddy/caddy"
[ -x "$CADDY" ] || { echo "skip: run pseo/tools/fetch_caddy.sh"; exit 77; }
W=$(mktemp -d /tmp/pseo-e2e.XXXXXX)   # short path: Unix socket paths are limited to 107 bytes
PIDS=()
cleanup() { for p in "${PIDS[@]}"; do kill "$p" 2>/dev/null; done; wait 2>/dev/null; rm -rf "$W"; }
trap cleanup EXIT
fail=0
check() { if [ "$2" = "$3" ]; then echo "ok   $1"; else echo "FAIL $1: got '$2', want '$3'"; fail=1; fi; }

mkdir -p "$W/pages" "$W/arts" "$W/run"
cat > "$W/pages/p.json" <<'JSON'
{"niche":"encanador","country":"BR","state":"PR","state_name":"Paraná","city":"Curitiba","slug":"curitiba","population":1,
 "neighborhoods":[{"name":"Batel","slug":"batel"}],
 "content":{"description":"Texto de teste em Curitiba. xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx",
 "faqs":[{"question":"P1?","answer":"R1 resposta."},{"question":"P2?","answer":"R2 resposta."},{"question":"P3?","answer":"R3 resposta."}],"local_facts":["f"]}}
JSON
(cd "$REPO" && "$BUILD/pseo" build --pages "$W/pages" --out "$W/arts" --base-domain pseo.test >/dev/null) || { echo "build failed"; exit 1; }

export PSEO_SOCKET="$W/run/p.sock"
"$BUILD/pseo-hostd" --artifacts "$W/arts" --socket "$PSEO_SOCKET" --budget-mb 64 2>"$W/hostd.log" & PIDS+=($!)

# Test site: same routes file as production, local CA instead of DNS-01 (no network, no real certificate).
PORT=18443
cat > "$W/Caddyfile" <<EOF2
{
	admin off
	local_certs
	skip_install_trust
	auto_https disable_redirects
	http_port 18080
	https_port $PORT
}
# Same layout as production: the platform wildcard (*.plat.test, like *.ideiasemacao.com.br) and the pSEO wildcard one level
# below it (*.pseo.plat.test, like *.pseo.ideiasemacao.com.br). A wildcard matches exactly one label, so they do not overlap.
*.pseo.plat.test:$PORT {
	tls internal
	import $REPO/ops/pseo/routes.caddy
}
# A non-pSEO route that must keep working while the daemon is down.
*.plat.test:$PORT {
	tls internal
	respond "platform ok" 200
}
EOF2
"$CADDY" validate --config "$W/Caddyfile" --adapter caddyfile >/dev/null 2>"$W/validate.log" || { cat "$W/validate.log"; exit 1; }
XDG_DATA_HOME="$W/xdg" XDG_CONFIG_HOME="$W/xdgc" "$CADDY" run --config "$W/Caddyfile" --adapter caddyfile 2>"$W/caddy.log" & PIDS+=($!)
for i in $(seq 1 50); do [ -S "$PSEO_SOCKET" ] && curl -sk --resolve admin.plat.test:$PORT:127.0.0.1 https://admin.plat.test:$PORT/ >/dev/null 2>&1 && break; sleep 0.2; done

get() { # host path [extra curl args] -> prints status
  local host=$1 path=$2; shift 2
  curl -sk -o "$W/body" -w '%{http_code}' --resolve "$host:$PORT:127.0.0.1" "$@" "https://$host:$PORT$path"
}
T=encanador-curitiba.pseo.plat.test

check "city page over TLS"              "$(get $T /)" 200
grep -q "<h1>Encanador em Curitiba</h1>" "$W/body" && echo "ok   city page content" || { echo "FAIL city page content"; fail=1; }
check "neighborhood page"               "$(get $T /batel)" 200
check "trailing slash"                  "$(get $T /batel/)" 200
check "unknown slug"                    "$(get $T /nao-existe)" 404
check "unknown tenant"                  "$(get nada-aqui.pseo.plat.test /)" 404
check "nested path never reaches daemon" "$(get $T /a/b)" 404
check "uppercase slug"                  "$(get $T /BATEL)" 404
check "NUL byte in path"                "$(get $T '/batel%00')" 404
check "POST refused"                    "$(get $T / -X POST -d x=1)" 405
# Gzip is the daemon's own and passes through untouched.
enc=$(curl -sk -o /dev/null -D - --resolve "$T:$PORT:127.0.0.1" -H 'Accept-Encoding: gzip' "https://$T:$PORT/" | tr -d '\r' | grep -i '^content-encoding' | tr 'A-Z' 'a-z')
check "gzip passthrough"                "$enc" "content-encoding: gzip"
# Forged routing headers from the client are overwritten by Caddy: asking for a tenant that exists through a host that
# does not must still be 404, and forging a different tenant on a valid host must not change the page served.
check "forged tenant on unknown host"   "$(get nada-aqui.pseo.plat.test / -H "X-Pseo-Tenant: encanador-curitiba" -H "X-Pseo-Slug: ")" 404
check "forged slug"                     "$(get $T /nao-existe -H "X-Pseo-Slug: batel")" 404
get $T / -H "X-Pseo-Tenant: outro" >/dev/null; grep -q "Curitiba" "$W/body" && echo "ok   forged tenant ignored" || { echo "FAIL forged tenant used"; fail=1; }
# The daemon never saw a client-controlled value: its metrics socket is separate and not routable.
check "metrics not reachable via proxy" "$(get $T /metrics)" 404

# Daemon down: 502 for pSEO, the other site keeps working.
kill "${PIDS[0]}"; wait "${PIDS[0]}" 2>/dev/null; sleep 0.3
check "daemon down -> 502"              "$(get $T /)" 502
check "platform route still works"      "$(get admin.plat.test /)" 200
# Daemon back: recovers without restarting Caddy.
"$BUILD/pseo-hostd" --artifacts "$W/arts" --socket "$PSEO_SOCKET" --budget-mb 64 2>>"$W/hostd.log" & PIDS+=($!)
for i in $(seq 1 25); do [ -S "$PSEO_SOCKET" ] && break; sleep 0.2; done
check "daemon back -> 200"              "$(get $T /)" 200

[ $fail = 0 ] && echo "e2e ok" || { echo "--- caddy log"; tail -15 "$W/caddy.log"; echo "--- hostd log"; tail -5 "$W/hostd.log"; }
exit $fail
