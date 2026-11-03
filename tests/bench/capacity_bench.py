#!/usr/bin/env python3
"""Capacity benchmark (openspec: plan-scale-out, 1.1 and 1.2).

Starts its own edge in a temporary directory and measures, with a closed-loop load generator (several processes, each
running asyncio): small and large static files, an authenticated API call, and the generation queue. It also samples
CPU and memory of the edge processes and measures the disk and creation time of a hosted site.

    python3 tests/bench/capacity_bench.py [--seconds 8] [--concurrency 64] [--sites 40] [--json out.json]

Prints a markdown report. docs/capacity.md keeps the numbers of the last reference run: always with the hardware, the
edge version and the date, because a number without them is folklore.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import multiprocessing
import os
import platform
import shutil
import signal
import statistics
import subprocess
import sys
import tempfile
import time
import uuid

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
BINARY = os.path.join(REPO, "edge-host", "edge_host")
OUTPUT = os.path.join(REPO, "ai-landing-engine", "output")
PORT = int(os.environ.get("BENCH_PORT", "18700"))


def http_call(method, path, body=None, token=None, port=PORT):
    import http.client
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    conn.request(method, path, body=json.dumps(body) if body is not None else None, headers=headers)
    response = conn.getresponse()
    raw = response.read()
    conn.close()
    try:
        return response.status, json.loads(raw) if raw else None
    except ValueError:
        return response.status, raw


async def _one(path, token, port):
    started = time.perf_counter()
    try:
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        auth = f"Authorization: Bearer {token}\r\n" if token else ""
        writer.write(f"GET {path} HTTP/1.1\r\nHost: bench\r\n{auth}Connection: close\r\n\r\n".encode())
        await writer.drain()
        data = await reader.read(-1)
        writer.close()
        status = int(data[9:12]) if data[:5] == b"HTTP/" else 0
        return status, time.perf_counter() - started, len(data)
    except OSError:
        return 0, time.perf_counter() - started, 0


async def _load(path, token, port, seconds, concurrency):
    results = []
    stop = time.perf_counter() + seconds

    async def worker():
        while time.perf_counter() < stop:
            results.append(await _one(path, token, port))

    await asyncio.gather(*[worker() for _ in range(concurrency)])
    return results


def _proc_main(args):
    path, token, port, seconds, concurrency = args
    return asyncio.run(_load(path, token, port, seconds, concurrency))


def run_load(path, token, seconds, concurrency, procs):
    per = max(1, concurrency // procs)
    with multiprocessing.Pool(procs) as pool:
        parts = pool.map(_proc_main, [(path, token, PORT, seconds, per)] * procs)
    results = [r for part in parts for r in part]
    ok = [r for r in results if r[0] == 200]
    lat = sorted(r[1] for r in ok) or [0.0]

    def pct(p):
        return lat[min(len(lat) - 1, int(len(lat) * p))] * 1000

    return {"requests": len(results), "ok": len(ok), "errors": len(results) - len(ok), "rps": round(len(ok) / seconds, 1),
            "p50_ms": round(pct(0.50), 2), "p95_ms": round(pct(0.95), 2), "p99_ms": round(pct(0.99), 2),
            "bytes_per_response": int(statistics.mean(r[2] for r in ok)) if ok else 0}


def edge_pids(workdir):
    out = []
    for pid in os.listdir("/proc"):
        if pid.isdigit():
            try:
                if os.readlink(f"/proc/{pid}/cwd") == workdir and "edge_host" in open(f"/proc/{pid}/cmdline").read():
                    out.append(int(pid))
            except OSError:
                pass
    return out


def sample(pids):
    ticks, rss = 0, 0
    for pid in pids:
        try:
            fields = open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()
            ticks += int(fields[11]) + int(fields[12])
            for line in open(f"/proc/{pid}/status"):
                if line.startswith("VmRSS:"):
                    rss += int(line.split()[1])
        except OSError:
            pass
    return ticks / os.sysconf("SC_CLK_TCK"), rss / 1024


def io_bytes(pids):
    total = 0
    for pid in pids:
        try:
            for line in open(f"/proc/{pid}/io"):
                if line.startswith(("read_bytes", "write_bytes")):
                    total += int(line.split()[1])
        except OSError:
            pass
    return total


def hardware():
    cpu = "?"
    for line in open("/proc/cpuinfo"):
        if line.startswith("model name"):
            cpu = line.split(":", 1)[1].strip()
            break
    mem = int([l for l in open("/proc/meminfo") if l.startswith("MemTotal")][0].split()[1]) // 1024
    return {"cpu": cpu, "cores": os.cpu_count(), "memory_mb": mem, "kernel": platform.release(), "python": platform.python_version()}


def dir_bytes(path):
    return sum(os.path.getsize(os.path.join(r, f)) for r, _d, fs in os.walk(path) for f in fs)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds", type=int, default=8)
    parser.add_argument("--concurrency", type=int, default=64)
    parser.add_argument("--procs", type=int, default=max(2, (os.cpu_count() or 4) // 2))
    parser.add_argument("--sites", type=int, default=40)
    parser.add_argument("--json")
    args = parser.parse_args()
    if not os.path.isfile(BINARY):
        sys.exit("edge_host not built")

    workdir = tempfile.mkdtemp(prefix="bench-")
    env = dict(os.environ, EDGE_PORT=str(PORT), EDGE_DEV_MODE="1", DEPLOY_SECRET="bench", ADMIN_USERNAME="benchadmin",
               ADMIN_PASSWORD="bench-admin-pass", EDGE_RATE_LIMIT_MAX="0", LLM_ENABLED="false", JOB_QUEUE_MAX="200")
    proc = subprocess.Popen([BINARY], cwd=workdir, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, preexec_fn=os.setsid)
    domains = []
    report = {"hardware": hardware(), "date": time.strftime("%Y-%m-%d"), "seconds": args.seconds, "concurrency": args.concurrency, "scenarios": {}}
    try:
        for _ in range(100):
            try:
                if http_call("GET", "/healthz")[0] == 200:
                    break
            except OSError:
                time.sleep(0.2)
        name = "bn" + uuid.uuid4().hex[:8]
        http_call("POST", "/api/register", {"username": name, "password": "senha12345", "email": name + "@example.test", "consent": True, "privacy_accepted": True})
        token = http_call("POST", "/api/login", {"username": name, "password": "senha12345"})[1]["token"]
        status, site = http_call("POST", "/api/sites", {"name": "Bench", "template": "salon"}, token)
        domain = site["site"]["domain"]
        domains.append(domain)
        site_dir = os.path.join(OUTPUT, domain)
        with open(os.path.join(site_dir, "big.bin"), "wb") as fh:
            fh.write(os.urandom(100 * 1024))
        small_path = f"/site/{domain}/index.html"
        report["page_bytes"] = os.path.getsize(os.path.join(site_dir, "index.html"))
        pids = edge_pids(workdir)
        report["edge_processes"] = len(pids)
        report["idle_rss_mb"] = round(sample(pids)[1], 1)

        scenarios = [("static_page", small_path, None), ("static_100kb", f"/site/{domain}/big.bin", None), ("api_me", "/api/me", token)]
        for label, path, tok in scenarios:
            cpu0, _ = sample(pids)
            io0 = io_bytes(pids)
            t0 = time.time()
            result = run_load(path, tok, args.seconds, args.concurrency, args.procs)
            wall = time.time() - t0
            cpu1, rss = sample(pids)
            result.update({"edge_cpu_cores": round((cpu1 - cpu0) / wall, 2), "edge_rss_mb": round(rss, 1), "edge_io_mb": round((io_bytes(pids) - io0) / 1048576, 1)})
            report["scenarios"][label] = result

        # Generation queue: how fast the runners drain a burst of jobs.
        jobs = []
        t0 = time.time()
        for _ in range(20):
            status, data = http_call("POST", f"/api/sites/{domain}/generation", {"idempotency_key": uuid.uuid4().hex}, token)
            if status == 202:
                jobs.append(data["id"])
        deadline = time.time() + 120
        pending = set(jobs)
        while pending and time.time() < deadline:
            for jid in list(pending):
                if http_call("GET", f"/api/jobs/{jid}", token=token)[1]["status"] in ("done", "failed"):
                    pending.discard(jid)
            time.sleep(0.3)
        done_in = time.time() - t0
        report["scenarios"]["generation_queue"] = {"jobs_accepted": len(jobs), "jobs_finished": len(jobs) - len(pending),
                                                   "seconds": round(done_in, 1), "jobs_per_minute": round(60 * (len(jobs) - len(pending)) / done_in, 1)}

        # Hosted sites: disk and creation time per site, and serving with many sites on disk.
        before = dir_bytes(site_dir)
        t0 = time.time()
        created = 0
        for i in range(args.sites):
            status, extra = http_call("POST", "/api/sites", {"name": f"Bench {i}", "template": "salon"}, token)
            if status == 201:
                domains.append(extra["site"]["domain"])
                created += 1
        report["sites"] = {"created": created, "seconds_per_site": round((time.time() - t0) / max(1, created), 3),
                           "disk_kb_per_site": round(before / 1024, 1)}
        report["sites"]["serving_with_many_sites"] = run_load(small_path, None, max(3, args.seconds // 2), args.concurrency, args.procs)
        report["final_rss_mb"] = round(sample(edge_pids(workdir))[1], 1)
    finally:
        if proc.poll() is None:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        for d in domains:
            shutil.rmtree(os.path.join(OUTPUT, d), ignore_errors=True)
        shutil.rmtree(workdir, ignore_errors=True)

    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=2)
    hw = report["hardware"]
    print(f"Hardware: {hw['cpu']}, {hw['cores']} cores, {hw['memory_mb']} MB, kernel {hw['kernel']} ({report['date']})")
    print(f"Load: {report['concurrency']} concurrent connections for {report['seconds']} s per scenario\n")
    print("| Scenario | req/s | p50 ms | p95 ms | p99 ms | errors | edge CPU (cores) | edge RSS MB |")
    print("|---|---|---|---|---|---|---|---|")
    for label, r in report["scenarios"].items():
        if "rps" in r:
            print(f"| {label} | {r['rps']} | {r['p50_ms']} | {r['p95_ms']} | {r['p99_ms']} | {r['errors']} | {r['edge_cpu_cores']} | {r['edge_rss_mb']} |")
    q = report["scenarios"]["generation_queue"]
    print(f"\nGeneration queue: {q['jobs_finished']}/{q['jobs_accepted']} jobs in {q['seconds']} s ({q['jobs_per_minute']} jobs/min)")
    s = report["sites"]
    print(f"Sites: {s['seconds_per_site']} s to create one, {s['disk_kb_per_site']} KB on disk each; "
          f"serving with {s['created'] + 1} sites on disk: {s['serving_with_many_sites']['rps']} req/s, p95 {s['serving_with_many_sites']['p95_ms']} ms")
    print(f"Memory: {report['idle_rss_mb']} MB idle, {report['final_rss_mb']} MB after the run ({report['edge_processes']} processes)")


if __name__ == "__main__":
    main()
