# pseo - programmatic local SEO (openspec change `add-pseo-wasm-platform`)

Status: all sections of the change are implemented (geo database, content CLI, Wasm build, host daemon, Caddy edge, benchmark).
Operations runbook: `OPERATIONS.md`. Benchmark and the Wasm-vs-static decision: `docs/pseo-benchmark.md`.

## Build and test

    cmake -S pseo -B build-pseo -DCMAKE_BUILD_TYPE=Release && cmake --build build-pseo -j && (cd build-pseo && ctest --output-on-failure)

C++20, reuses the vendored SQLite and nlohmann/json of `edge-host/vendor`. `curl` must be on PATH for the LLM calls.

## Geo database

    pseo init-db --db pseo_geo.db
    pseo ingest-ibge --db pseo_geo.db --file municipios.csv                  # codigo_ibge;nome;uf;populacao
    pseo ingest-geonames --db pseo_geo.db --file cities15000.txt             # GeoNames dump; BR is skipped (IBGE wins)
    pseo ingest-admin1 --db pseo_geo.db --file admin1CodesASCII.txt          # readable GeoNames state names
    pseo ingest-neighborhoods --db pseo_geo.db --file bairros.csv            # pais;uf;cidade_slug;bairro

All ingestions are idempotent (upsert, one transaction each). The slug of an existing city never changes. A slug that
already exists in the same state gets the city code appended (`curitiba-4100001`). GeoNames cities are stored with
`ibge_code = "gn<geonameid>"`. GeoNames data is CC-BY 4.0: credit GeoNames on the published pages.

### Neighborhood coverage

IBGE has no complete neighborhood list: the Census neighborhood mesh covers only part of the municipalities. GeoNames
`PPLX` features (sections of populated places) are partial too. The ingestion therefore takes a plain CSV, so any
source can feed it; cities without rows simply generate pages without neighborhood sections. Cities that do not match
a slug are counted as `skipped` in the output. Run `pseo select` to see the neighborhood count per city.

## Content batch

    export OPENAI_API_KEY=...            # or GOOGLE_API_KEY with --provider google
    pseo select   --db pseo_geo.db --niche "encanador 24h" --state PR
    pseo generate --db pseo_geo.db --niche "encanador 24h" --state PR --out pages --cache pseo-cache \
                  --concurrency 4 --max-cost-usd 5

- An unknown scope exits with status 3 before any LLM call.
- Valid answers are cached by (niche, location, prompt version); a re-run skips them.
- Every answer is validated (JSON schema, lengths, placeholders, city mentioned, language) and compared with the other
  pages of the batch; near-duplicates are regenerated. Rejected answers are retried, then reported as failed.
- `--max-cost-usd` is an estimate from token counts and per-model prices (`BatchOptions`), not a billing figure.
- Output: `pages/<country>/<state>/<city_slug>.json`, the input of the (pending) Wasm build step.

## Wasm build

    pseo/tools/fetch_toolchain.sh            # Wasmtime 50.0.1 + wasi-sdk 34 into pseo/third_party (git-ignored, ~220 MB)
    pseo build --pages pages --out artifacts --base-domain paginas.example.com [--contact-url URL] [--index-neighborhoods 1]

Each city JSON becomes one tenant `<niche>-<city>` with one page per neighborhood: HTML (inline CSS, no JavaScript,
canonical, Open Graph, FAQPage JSON-LD, GeoNames/OSM attribution) and its gzip variant are embedded in C++, compiled to
wasm32 with wasi-sdk (freestanding, no imports) and AOT-compiled to `<tenant>.cwasm` plus `<tenant>.meta.json`
(content and artifact SHA-256, Wasmtime version, compile flags). The same input always gives the same artifact hash.

A `.cwasm` only loads in the Wasmtime version and with the engine flags it was compiled for; rebuild every artifact when
`WASMTIME` in `fetch_toolchain.sh` changes. Neighborhood pages are `noindex` unless `--index-neighborhoods 1`.

## Host daemon

`pseo-hostd` serves the built `.cwasm` modules over a Unix socket (single thread, epoll, minimal HTTP/1.1).

```
pseo-hostd --artifacts DIR --socket /run/pseo/pages.sock --metrics-socket /run/pseo/metrics.sock \
           --budget-mb 512 [--allow-uid UID] [--max-instance-mb 16] [--fuel 20000000]
```

- Routing: `X-Pseo-Tenant` and `X-Pseo-Slug` headers set by the terminator (empty slug = city page). Missing, duplicate or malformed headers give 400, unknown tenant or slug 404, a refused artifact 502, a runaway or trapped module 500. Only GET and HEAD.
- Pool: LRU bounded by `--budget-mb` (artifact size + linear memory per resident tenant). Evicted tenants load again from disk on demand.
- Safety: each artifact is checked against its `.meta.json` (sha256, ABI, Wasmtime version) before Wasmtime loads it, because a `.cwasm` is native code. Keep the artifact directory writable only by the build user.
- `SIGHUP` rescans the directory (new or rebuilt artifacts); `SIGTERM` stops.
- Metrics (Prometheus text) on the metrics socket: `curl --unix-socket /run/pseo/metrics.sock http://x/metrics`.

## Edge (Caddy)

`ops/pseo/routes.caddy` maps `https://<tenant>.<base>/<slug>` to the daemon's headers over the Unix socket; `ops/pseo/site.caddy` is the production wildcard site (DNS-01). To enable it, copy `site.caddy` into `ops/pseo/enabled/`, set `PSEO_BASE_DOMAIN`, and share the daemon's socket directory with the Caddy container (`PSEO_RUN_DIR`, mounted at `/run/pseo`). Use a domain separate from the platform and customer domains.

End to end test (TLS -> Caddy -> daemon, local CA): run `tools/fetch_caddy.sh`, build, then `ctest -R e2e_edge`.
