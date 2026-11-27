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
# The core tests are the ones in EDGE_TEST_SOURCES (they link only src/core); read the list from CMakeLists.txt so a
# new core test is built and counted without editing this script. The Postgres/SQLite tests are not core tests.
TESTS="$(awk '/set\(EDGE_TEST_SOURCES/{on=1;next} on{n=$0; gsub(/[ )]/,"",n); if(n!="") print n; if($0 ~ /\)/) exit}' "$REPO/edge-host/CMakeLists.txt" \
  | sed -E 's#^tests/##; s#\.cpp$##')"
[ -n "$TESTS" ] || { echo "no core tests found in edge-host/CMakeLists.txt"; exit 1; }
# shellcheck disable=SC2086
cmake --build "$BUILD" -j"$(nproc)" --target $TESTS
(cd "$BUILD" && ctest --output-on-failure -R "^($(echo $TESTS | tr ' ' '|'))$")
cd "$REPO"
gcovr --root "$REPO" --object-directory "$BUILD" --filter 'edge-host/src/core/' \
  --print-summary --fail-under-line "$THRESHOLD"
