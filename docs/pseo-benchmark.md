# pSEO density and latency benchmark

Change `add-pseo-wasm-platform`, tasks 6.1, 6.2 and 7.4. Reproduce with `pseo/tools/bench.sh BUILD_DIR WORK_DIR` (daemon and
backends) and `pseo/tools/bench_caddy.sh BUILD_DIR WORK_DIR` (Caddy). Measured on 2026-11-13.

**Decision (2026-11-13): static pages.** The first version served pages from WebAssembly modules. The comparison below
showed that for plain generated HTML it costs memory and a cold-start tail and buys nothing, so the product owner chose static
pages. The daemon now serves one `.pack` file per tenant through `mmap`. Section "Current backend" has the numbers for what
is shipped; the Wasm numbers are kept at the end as the record behind the decision.

## Setup and limits of the measurement

- 3,000 synthetic tenants (`pseo/tools/bench_gen.py`): one city and 12 neighborhoods each (13 pages), ~145 KB per pack,
  434 MB of packs. Text is random words of realistic length, not real content.
- Daemon pinned to CPU 0 (inside a 1 GB cgroup, no swap, for the Wasm runs); load generator on CPU 1; Unix socket, same machine.
- **This is not a 1 vCPU VPS.** It is a 16-core desktop with two cores pinned, so absolute speeds are optimistic and there
  is no noisy neighbour. The page cache was warm: "cold" below means a pack not yet mapped, not a cold disk.
- Request mix: zipf(1.0) over tenants unless stated (an assumption, not measured traffic), uniform as the worst case.
  Each request picks the city page or one of 12 neighborhoods, asks for gzip and reuses one connection.

## Current backend: page packs mapped with mmap

Memory is the mapped file bytes that were touched: clean file-backed pages the kernel can reclaim, shared with the page cache.
The pool budget (`--budget-mb`) counts the size of the mapped packs, so it bounds the daemon's RSS directly.

| Scenario (3,000 tenants) | Mapped | RSS | Hit rate | p50 | p99 | Throughput |
|---|---|---|---|---|---|---|
| Budget 4 GB, uniform (everything mapped) | 3,000 | 439 MB | 98% | 8.4 us | 584 us | 47k req/s |
| Budget 256 MB, zipf | 1,852 | 248 MB | 91% | 8.2 us | 528 us | 38k req/s |
| Budget 64 MB, zipf | ~440 | 63 MB | 69% | 8.0 us | 807 us | 31k req/s |
| Budget 64 MB, uniform (worst case) | ~440 | 61 MB | 15% | 15.4 us | 513 us | 31k req/s |
| Budget 16 MB, uniform | ~110 | 19 MB | 4% | 14.9 us | 514 us | 31k req/s |
| 8 connections, everything mapped | 3,000 | 434 MB | 98% | 31 us | 1,167 us | 81k req/s |
| Through Caddy (HTTP over a Unix socket), budget 256 MB | | 247 MB (Caddy 44 MB) | | 39 us | 658 us | 13k req/s |
| Through Caddy over TLS (curl, 300 tenants) | | | | 1,091 us (TTFB) | 2,841 us | |

- **3,000 tenants fit with a wide margin:** 439 MB with every pack mapped, and as little as 19 to 63 MB with a small budget,
  where cold tenants are just re-mapped. The previous Wasm backend needed 800 MB for the same tenants (45% less now at full
  residency, and a tenth of that with a small budget).
- **The p99 is the first load of each pack, not the lookup.** The first time a tenant is served the daemon reads the pack once
  to check its sha256 (about 0.5 ms for 145 KB with the software SHA-256). After that, re-mapping an evicted pack costs
  a few microseconds (about 4 us of mmap and structure validation, derived from the daemon's cold-load time minus the first
  loads; the client sees ~7 us more at p50 because the new mapping has to fault its pages in). That is why the p99 is ~0.5 ms in every row (3,000 first loads in
  90,000 requests) and why a smaller budget barely moves it.
- **Miss cost is small, so the budget can be small.** With 64 MB the hit rate drops to 69% under zipf, but a miss is a few
  microseconds instead of the ~0.6 ms a Wasm instance took. A small budget is the better default: it keeps memory tiny and leaves the page
  cache to the OS. The shipped default is 128 MB (the unit uses 256).
- **Warm hit:** ~0.5 us inside the daemon, ~8 us at the client (almost all of it the socket round trip).
- **Caddy adds ~31 us at p50** (39 vs 8 us). **"TTFB in microseconds" holds at the daemon, not for a visitor:** the TLS
  line (1.1 ms) is dominated by curl's own overhead and one first load per request, and a real visitor adds network round
  trips and the TLS handshake. The Core Web Vitals benefit comes from tiny, JS-free, gzip-ready pages.
- **5,000 tenants and beyond are not a memory problem** with this backend: the budget, not the tenant count, decides RSS.
  Disk and the page cache become the limit (145 KB per tenant here), which is not measured on a real 1 GB host.

### Same pages, three lookup strategies (no HTTP layer, uniform, 3,000 tenants)

| Backend | Lookup p50 | p99 | RSS after 300k requests |
|---|---|---|---|
| Pack pool, everything mapped (shipped) | 0.5 us | 473 us (first loads) | 442 MB |
| One file per page, kept mapped | 0.6 us | 58 us | 168 MB |
| One file per page, `open`+`mmap` per request | 3.3 us | 7 us | 7 MB |

Opening every file per request is the smallest and has no tail, at 3 us per lookup, which is invisible next to the socket
(8 us). The shipped pool is faster per hit but keeps mappings; with a small `--budget-mb` it behaves like the small row.
If memory ever matters more than 0.5 us, set the budget low: no code change needed.

## Wasm backend (replaced; kept as the record behind the decision)

### Memory: does 3,000 pages fit in 1 GB?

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

### Wasm backend: latency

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

### Wasm vs static files (the comparison that led to the decision)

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

The product owner's decision followed this comparison: for plain generated HTML the Wasm backend matched the static warm path,
had a cold-start tail (p99.9 874 us against 13 us) and used about a hundredth of the memory (800 MB against 8 MB). Its
isolation only pays when page code is dynamic or untrusted per tenant, which it is not here.

