#!/usr/bin/env python3
"""Throughput of the transactional write path with the global write lock (openspec: migrate-sqlite-to-postgres, 6.5).

Starts the edge on the engine chosen by EDGE_BINARY (SQLite by default; tests/pg_edge_wrapper.sh for Postgres), then has
N client threads create audit-chained plans (a read-decide-write transaction, the heaviest common write) for a fixed
time. Prints writes per second and latency percentiles.

    python3 tests/bench/write_throughput.py [--threads 8] [--seconds 10]
"""
import argparse
import concurrent.futures as cf
import os
import shutil
import statistics
import sys
import tempfile
import time
import uuid

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from test_plans import call, start_edge, stop_edge, ADMIN_USER, ADMIN_PASS  # noqa: E402

PORT = int(os.environ.get("BENCH_PORT", "18560"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--threads", type=int, default=8)
    ap.add_argument("--seconds", type=float, default=10)
    args = ap.parse_args()
    workdir = tempfile.mkdtemp(prefix="bench-write-")
    proc = start_edge(PORT, workdir, {})
    try:
        admin = call("POST", "/api/login", {"username": ADMIN_USER, "password": ADMIN_PASS}, port=PORT)[1]["token"]
        deadline = time.time() + args.seconds
        lat, errors = [], [0]

        def worker(_):
            mine = []
            while time.time() < deadline:
                t0 = time.perf_counter()
                status = call("POST", "/api/admin/plans", {"code": "b-" + uuid.uuid4().hex[:10], "name": "Bench"}, admin, port=PORT)[0]
                mine.append(time.perf_counter() - t0)
                if status != 201:
                    errors[0] += 1
            return mine
        t0 = time.time()
        with cf.ThreadPoolExecutor(max_workers=args.threads) as pool:
            for part in pool.map(worker, range(args.threads)):
                lat.extend(part)
        elapsed = time.time() - t0
        ok = len(lat) - errors[0]
        lat.sort()
        pct = lambda p: lat[min(len(lat) - 1, int(len(lat) * p))] * 1000
        print("engine=%s threads=%d: %d writes in %.1f s = %.0f writes/s (errors %d); latency p50 %.1f ms, p95 %.1f ms, p99 %.1f ms"
              % ("postgres" if "pg_edge_wrapper" in os.environ.get("EDGE_BINARY", "") else "sqlite", args.threads, ok, elapsed, ok / elapsed,
                 errors[0], pct(0.5), pct(0.95), pct(0.99)))
        chain = call("GET", "/api/moderation/audit", token=admin, port=PORT)[1]
        print("audit chain intact after the run: %s (%d rows)" % (chain["intact"], chain["rows"]))
        return 0 if chain["intact"] and errors[0] == 0 else 1
    finally:
        stop_edge(proc)
        shutil.rmtree(workdir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
