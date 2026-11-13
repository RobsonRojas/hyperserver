# pSEO density and latency benchmark

Change `add-pseo-wasm-platform`, tasks 6.1 and 6.2. Reproduce with `pseo/tools/bench.sh BUILD_DIR WORK_DIR` (daemon and
backends) and `pseo/tools/bench_caddy.sh BUILD_DIR WORK_DIR` (Caddy). Measured on 2026-11-13.

## Setup and limits of the measurement

- 3,000 synthetic tenants (`pseo/tools/bench_gen.py`): one city and 12 neighborhoods each (13 pages), ~160 KB `.cwasm`,
  480 MB of artifacts. Text is random words of realistic length, not real content.
- Daemon pinned to CPU 0 inside a 1 GB cgroup (`MemoryMax=1G`, no swap); load generator on CPU 1; Unix socket, same machine.
- **This is not a 1 vCPU VPS.** It is a 16-core desktop with two cores pinned, so absolute speeds are optimistic and there
  is no noisy neighbour. The page cache was warm, so "cold load" below means a cold *instance*, not a cold *disk*.
- Request mix: zipf(1.0) over tenants unless stated (an assumption, not measured traffic), uniform as worst case.
  Each request picks the city page or one of 12 neighborhoods, asks for gzip and reuses one connection.

## 6.1 Memory: does 3,000 pages fit in 1 GB?

| Scenario | Resident instances | RSS | of which file-backed | Check |
|---|---|---|---|---|
| Every tenant resident | 3,000 | **799 MB** | 747 MB | passes (< 1 GB) |
| Budget 1,024 MB, zipf | 2,531 | 644 MB | 600 MB | passes |
| Budget 256 MB, zipf | 632 | 156 MB | 143 MB | passes |

- With every tenant resident the daemon peaks at 800 MB, inside the 1 GB limit, and nothing was killed. About 94% of it is
  file-backed (the `mmap`'d `.cwasm`, whose linear-memory image Wasmtime maps copy-on-write), which the kernel can
  reclaim under pressure. Anonymous memory is only 52 MB.
- That leaves roughly 200 MB for Caddy (45 MB), the OS and anything else on the box. **3,000 fits with little margin;
  5,000 does not fit resident** (extrapolating ~270 KB per tenant gives ~1.3 GB), so it relies on the LRU.
- The pool counts 424 KB per instance (artifact size + linear memory) against the budget, while the measured cost is ~265 KB
  of RSS. The budget is conservative by about 1.6x, which is the safe direction.
- Virtual size is 10 to 13 GB because Wasmtime reserves address space per instance: never set an address-space limit
  (`LimitAS`/`ulimit -v`) on the daemon.

## 6.1 Latency

Client-side latency over the Unix socket, one connection, with percentiles in microseconds:

| Scenario | Throughput | p50 | p90 | p99 | p99.9 |
|---|---|---|---|---|---|
| Daemon, every tenant resident (uniform) | 37k req/s | 10 | 12 | 811 | 1,003 |
| Daemon, budget 1 GB, zipf | 29k req/s | 10 | 13 | 788 | 1,020 |
| Daemon, budget 256 MB, zipf | 24k req/s | 10 | 61 | 647 | 713 |
| Daemon, budget 256 MB, uniform (worst case) | 15k req/s | 53 | 62 | 624 | 729 |
| Daemon, 8 connections (queueing on one CPU) | 45k req/s | 95 | 246 | 1,772 | 3,095 |
| Through Caddy (HTTP over Unix socket) | 11k req/s | 43 | 68 | 903 | 1,829 |
| Through Caddy over TLS (curl, 300 tenants) | n/a | 1,087 (TTFB) | 1,200 | 2,637 | n/a |

- **Warm hit: ~2.5 us inside the daemon, ~10 us at the client.** The p99 is not the page lookup: it is the cold instance
  load (mmap, instantiate, ~610 to 650 us each, 3,000 of them in the first run), which dominates the tail as long as tenants
  are being loaded for the first time or after eviction.
- **Cache hit rate.** With 256 MB (632 instances) and zipf(1.0) over 3,000 tenants the hit rate was 74%; under uniform
  traffic it was 21%. Real hit rate depends on the real traffic distribution, which we do not have.
- **Caddy adds ~33 us at p50** on this machine (43 vs 10 us).
- **The "TTFB in microseconds" claim holds at the daemon, not for a visitor.** The TLS measurement (1.1 ms p50) is
  dominated by curl's own overhead and, here, a cold load per request; a real visitor also pays network round trips and the
  TLS handshake, which are milliseconds. The Core Web Vitals benefit comes from tiny, JS-free, gzip-ready pages, not from the
  microsecond lookup.
- Caddy RSS was 45 MB.

## 6.2 Is Wasm worth keeping? The same pages as static files

Same 3,000 tenants, same pages (gzip variant), no HTTP layer, uniform traffic, one core:

| Backend | Lookup p50 | p99 | p99.9 | RSS after 300k requests |
|---|---|---|---|---|
| Wasm pool (`.cwasm`, all resident) | 2.5 us | 540 us | 874 us | **800 MB** |
| Static files, kept `mmap`'d | 0.6 us | 8 us | 66 us | 170 MB |
| Static files, `open`+`mmap` per request | 3.3 us | 7 us | 13 us | **8 MB** |

Measured fact: for pages that are plain generated HTML, a static file server matches the Wasm warm path, has no cold-start
tail (p99.9 13 us vs 874 us) and uses about a hundredth of the memory (8 MB vs 800 MB). It needs no instance pool, no
LRU, no artifact compatibility checks, no fuel limits and no Wasmtime version pinning. (Its pages also live in the OS page
cache, which is not counted in RSS, and which the Wasm file mappings share in the same way.)

What Wasm gives that static files do not: an isolation boundary (linear memory, no imports, fuel) and a single hash-verified
artifact per tenant. **Those only matter if page code is not trusted or is dynamic per tenant** (a form handler, A/B logic,
tenant-authored templates). In the current design the code in every module is the same stub and the only per-tenant input is
HTML produced by our own pipeline, so the sandbox protects against nothing that is currently possible.

### Decision (recommendation, to be confirmed by the product owner)

1. **If pages stay static HTML, replace the Wasm backend with a static pack server** (same daemon, same routing contract and
   Caddy config; the backend becomes `open`+`mmap` of per-tenant files). The density target is then met with large margin
   (3,000 tenants in ~8 MB resident; disk and page cache, not process memory, become the limit) and the cold-start tail disappears. Sections 1, 2, the
   renderer, the Caddy edge and the release tooling are reused unchanged; the Wasm build (`build.h`, `wasm_host.h`, the
   module stub) would not be used.
2. **Keep Wasm only if per-tenant dynamic logic is on the roadmap**, where the isolation is the point. Then budget for
   ~270 KB resident per active tenant and a ~0.6 ms cold start, and size the pool, not the tenant count, for the VPS.

Nothing has been removed: the Wasm path is complete, tested and works, so keeping it costs only the memory above.
