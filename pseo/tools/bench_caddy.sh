#!/usr/bin/env bash
# Latency through Caddy (openspec: add-pseo-wasm-platform, 6.1). Needs the artifacts made by bench.sh and tools/fetch_caddy.sh.
#   bench_caddy.sh BUILD_DIR WORK_DIR
# Two measurements: (1) the pseo-bench load generator against Caddy over a Unix socket (HTTP, no TLS: the cost of the
# proxy hop), and (2) curl over TLS/HTTP2 on one connection (includes the TLS record layer and curl's own overhead, and
# every request is for a different tenant, so each one is also a cold instance load).
set -uo pipefail
BUILD=$(cd "${1:?usage: bench_caddy.sh BUILD_DIR WORK_DIR}" && pwd); WORK=$(cd "${2:?}" && pwd)
HERE="$(cd "$(dirname "$0")" && pwd)"; REPO="$(cd "$HERE/../.." && pwd)"; CADDY="$HERE/../third_party/caddy/caddy"
[ -x "$CADDY" ] || { echo "run tools/fetch_caddy.sh first"; exit 77; }
cd "$WORK"; D=$(mktemp -d /tmp/pseo-bc.XXXXXX); export PSEO_SOCKET=$D/p.sock
cat > "$D/Caddyfile" <<EOF2
{
	admin off
	auto_https disable_redirects
	local_certs
	skip_install_trust
	https_port 18445
}
http://*.pseo.test {
	bind unix/$D/c.sock
	import $REPO/ops/pseo/routes.caddy
}
*.pseo.test:18445 {
	tls internal
	import $REPO/ops/pseo/routes.caddy
}
EOF2
taskset -c 0 "$BUILD/pseo-hostd" --artifacts arts --socket "$PSEO_SOCKET" --budget-mb 256 2>/dev/null & H=$!
XDG_DATA_HOME=$D/xdg taskset -c 0 "$CADDY" run --config "$D/Caddyfile" --adapter caddyfile 2>/dev/null & C=$!
trap 'kill $C $H 2>/dev/null; wait 2>/dev/null; rm -rf "$D"' EXIT
sleep 2; chmod 666 "$D/c.sock" 2>/dev/null
echo "== through Caddy, HTTP over a Unix socket (daemon and Caddy share CPU 0)"
taskset -c 1 "$BUILD/pseo-bench" socket --socket "$D/c.sock" --host-suffix .pseo.test --artifacts arts --requests 60000 --zipf 1.0 --pid "$H" | grep -v "status 200"
echo "caddy $(grep VmRSS /proc/$C/status)"
echo "== over TLS, curl, one HTTP/2 connection, 300 tenants (each also a cold load)"
args=(); res=()
for t in $(ls arts | grep '\.pack$' | head -300 | sed 's/\.pack$//'); do args+=(-o /dev/null "https://$t.pseo.test:18445/bairro-1"); res+=(--resolve "$t.pseo.test:18445:127.0.0.1"); done
LC_ALL=C taskset -c 1 curl -sk "${res[@]}" -w '%{time_starttransfer} %{http_code}\n' "${args[@]}" > "$D/tls.txt"
LC_ALL=C awk '{print $1*1e6}' "$D/tls.txt" | sort -n | LC_ALL=C awk '{a[NR]=$1} END{printf "n=%d p50=%.0f us p90=%.0f p99=%.0f max=%.0f (time to first byte)\n", NR, a[int(NR*.5)+1], a[int(NR*.9)+1], a[int(NR*.99)+1], a[NR]}'
awk '{print "status " $2}' "$D/tls.txt" | sort | uniq -c
