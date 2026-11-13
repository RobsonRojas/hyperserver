#!/usr/bin/env bash
# Density/latency benchmark (openspec: add-pseo-wasm-platform, 6.1 and 6.2). Results go to WORK/report.txt.
#   bench.sh BUILD_DIR WORK_DIR [N_TENANTS=3000]
# BUILD_DIR holds pseo, pseo-hostd and pseo-bench (cmake build); needs tools/fetch_toolchain.sh. Generation and build are
# skipped when WORK_DIR already has the artifacts. The daemon runs pinned to CPU 0 inside a 1 GB systemd scope (no swap)
# when `systemd-run --user` works, otherwise only pinned. The load generator is pinned to CPU 1.
set -uo pipefail
BUILD=$(cd "${1:?usage: bench.sh BUILD_DIR WORK_DIR [N]}" && pwd); WORK=$(mkdir -p "${2:?}" && cd "$2" && pwd); N=${3:-3000}
HERE="$(cd "$(dirname "$0")" && pwd)"; REPO="$(cd "$HERE/../.." && pwd)"
cd "$WORK"
SOCK=$(mktemp -u /tmp/pseo-bench.XXXXXX.sock); MSOCK=$SOCK.m
REPORT=$WORK/report.txt; : > "$REPORT"
say() { echo "$@" | tee -a "$REPORT"; }

if [ "$(ls arts/*.cwasm 2>/dev/null | wc -l)" -lt "$N" ]; then
  python3 -I "$HERE/bench_gen.py" pages "$N"
  say "building $N tenants..."
  ( cd "$REPO" && ls "$WORK/pages" | xargs -P "$(nproc)" -I{} "$BUILD/pseo" build --pages "$WORK/pages/{}" --out "$WORK/arts" --base-domain paginas.test >/dev/null )
fi
say "artifacts: $(ls arts/*.cwasm | wc -l), $(du -sh arts | cut -f1) on disk; $(nproc) cores on this machine, daemon pinned to 1"

SCOPE=(); systemd-run --user --scope -q -p MemoryMax=1G -p MemorySwapMax=0 true 2>/dev/null && SCOPE=(systemd-run --user --scope -q -p MemoryMax=1G -p MemorySwapMax=0)
daemon_run() {  # label budget_mb zipf conns requests
  rm -f "$SOCK" "$MSOCK"
  "${SCOPE[@]}" taskset -c 0 "$BUILD/pseo-hostd" --artifacts arts --socket "$SOCK" --metrics-socket "$MSOCK" --budget-mb "$2" 2>/dev/null &
  sleep 1.5; local P; P=$(pgrep -n -x pseo-hostd)
  say; say "== daemon: $1 (budget $2 MB, zipf $3, $4 conn(s))"
  taskset -c 1 "$BUILD/pseo-bench" socket --socket "$SOCK" --artifacts arts --requests "$5" --zipf "$3" --conns "$4" --pid "$P" 2>&1 | grep -v "status 200" | tee -a "$REPORT"
  curl -s --unix-socket "$MSOCK" http://x/metrics | grep -E "^pseo_(pool_(hits|misses|evictions)_total|pool_resident_instances)" | tr '\n' ' ' | tee -a "$REPORT"; echo | tee -a "$REPORT"
  grep VmHWM /proc/"$P"/status | tee -a "$REPORT"
  kill "$P"; wait 2>/dev/null
}
daemon_run "every tenant resident" 4096 0 1 150000
daemon_run "1 GB budget, zipf 1.0" 1024 1.0 1 90000
daemon_run "256 MB budget, zipf 1.0" 256 1.0 1 90000
daemon_run "256 MB budget, uniform (worst case)" 256 0 1 90000
daemon_run "8 connections" 512 1.0 8 200000

for b in wasm static-mmap static-open; do
  say; say "== in-process backend: $b (no HTTP layer, uniform over $N tenants)"
  taskset -c 0 "$BUILD/pseo-bench" inproc --backend "$b" --artifacts arts --pages pages --static static --requests 300000 --zipf 0 --budget-mb 4096 2>&1 | tee -a "$REPORT"
done
say; say "report: $REPORT"
