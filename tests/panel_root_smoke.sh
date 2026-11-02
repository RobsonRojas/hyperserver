#!/bin/bash
# The panel is served at the root of its own host with and without HOST_ROUTING_ENFORCE, and errors the edge
# produces itself carry a Content-Type and a body (openspec: fix-panel-host-root-and-h3).
# Usage: tests/panel_root_smoke.sh <edge_host binary>   (run from the repository root)
set -u
BIN=${1:?path to edge_host binary}
ROOT=$PWD
W=$(mktemp -d)
PIDS=()
cleanup() {
  for p in "${PIDS[@]}"; do pkill -P "$p" 2>/dev/null; kill "$p" 2>/dev/null; done
  # The edge forks worker processes; stop every one that runs from this test's directory.
  for p in $(pgrep -x edge_host 2>/dev/null); do
    case "$(readlink /proc/$p/cwd 2>/dev/null)" in "$W"*) kill "$p" 2>/dev/null ;; esac
  done
  rm -rf "$W"
}
trap cleanup EXIT

mkdir -p "$W/edge-host" "$W/ai-landing-engine/output/site1.test"
cp "$BIN" "$W/edge-host/edge_host"
ln -s "$ROOT/edge-host/migrations" "$W/edge-host/migrations"
ln -s "$ROOT/edge-host/seeds" "$W/edge-host/seeds"
ln -s "$ROOT/admin-panel" "$W/admin-panel"
echo "<h1>site1</h1>" > "$W/ai-landing-engine/output/site1.test/index.html"

start() { # start <port> <enforce>
  (cd "$W/edge-host" && EDGE_PORT=$1 EDGE_BIND=127.0.0.1 EDGE_DEV_MODE=1 HOST_ROUTING_ENFORCE=$2 \
    ADMIN_USERNAME=root ADMIN_PASSWORD='x12345678Aa!' exec ./edge_host >"$W/log.$1" 2>&1) &
  PIDS+=($!)
  for _ in $(seq 30); do curl -s -o /dev/null "http://127.0.0.1:$1/healthz" && return; sleep 0.3; done
}

fail=0
req() { # req <port> <host> <path> -> prints "status|content-type" and writes the body to $W/body
  curl -s -o "$W/body" -w '%{http_code}|%{content_type}' -H "Host: $2" "http://127.0.0.1:$1$3"
}
expect_status() { # <label> <port> <host> <path> <status>
  local got; got=$(req "$2" "$3" "$4"); got=${got%%|*}
  [ "$got" = "$5" ] || { echo "FAIL $1: $3$4 expected $5, got $got"; fail=1; }
}
expect_panel() { # <label> <port> <host>  : / returns 200 html with the panel page
  local got; got=$(req "$2" "$3" "/")
  [ "${got%%|*}" = "200" ] && [[ "${got#*|}" == text/html* ]] && grep -qi 'meus sites\|<title' "$W/body" \
    || { echo "FAIL $1: $3/ is not the panel (got $got)"; fail=1; }
}
expect_error_body() { # <label> <port> <host> <path>: 404 with a text content type and a non-empty body
  local got; got=$(req "$2" "$3" "$4")
  [ "${got%%|*}" = "404" ] && [[ "${got#*|}" == text/* ]] && [ -s "$W/body" ] \
    || { echo "FAIL $1: $3$4 expected a 404 with Content-Type and body (got $got, $(wc -c <"$W/body") bytes)"; fail=1; }
}

for mode in false true; do
  [ "$mode" = true ] && port=18091 || port=18090
  start $port $mode
  expect_panel "enforce=$mode admin root" $port admin.ideiasemacao.com.br
  expect_panel "enforce=$mode user root" $port usuario.ideiasemacao.com.br
  expect_status "enforce=$mode site root keeps its site" $port site1.test / 200
  grep -q 'site1' "$W/body" && ! grep -qi '<title' "$W/body" || { echo "FAIL enforce=$mode: site1.test/ served something else"; fail=1; }
  expect_error_body "enforce=$mode unknown host" $port naoexiste.test /
  expect_error_body "enforce=$mode missing file on a site" $port site1.test /nao-existe.html
done

# Same neutral body for every 404, so an error never says where a route lives.
start 18092 true
a=$(req 18092 admin.ideiasemacao.com.br /index.html >/dev/null; cat "$W/body")
b=$(req 18092 naoexiste.test /qualquer >/dev/null; cat "$W/body")
[ -n "$a" ] && [ "$a" = "$b" ] || { echo "FAIL: 404 bodies differ between a route owned elsewhere and an unknown path"; fail=1; }

[ "$fail" = 0 ] && echo "panel_root_smoke: ok" || exit 1
