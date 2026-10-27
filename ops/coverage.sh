#!/usr/bin/env bash
# Line coverage of the core modules (openspec: productionize-runtime-p1, 1.4).
# Builds the C++ unit tests with gcov instrumentation, runs them, and fails when line
# coverage of edge-host/src/core/ is below the threshold in ops/coverage-threshold.txt.
# The threshold is a ratchet: raise it when coverage goes up, never lower it.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/.." && pwd)"
BUILD="$REPO/edge-host/build-coverage"
THRESHOLD="$(tr -d '[:space:]' < "$HERE/coverage-threshold.txt")"

rm -rf "$BUILD" && mkdir -p "$BUILD"

cmake -S "$REPO/edge-host" -B "$BUILD" -DEDGE_COVERAGE=ON -DCMAKE_BUILD_TYPE=Debug > "$BUILD/cmake.log" 2>&1
cmake --build "$BUILD" -j"$(nproc)" --target test_http_request test_run_process test_domain_verify test_core_paths_signature
(cd "$BUILD" && ctest --output-on-failure)
cd "$REPO"
gcovr --root "$REPO" --object-directory "$BUILD" --filter 'edge-host/src/core/' \
  --print-summary --fail-under-line "$THRESHOLD"
