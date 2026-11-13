# pseo - programmatic local SEO (openspec change `add-pseo-wasm-platform`)

Status: all sections of the change are implemented (geo database, content CLI, page packs, host daemon, Caddy edge, benchmark). Pages are served as static
packs through mmap; an earlier WebAssembly backend was replaced after the benchmark (see `docs/pseo-benchmark.md`).
Operations runbook: `OPERATIONS.md`.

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

    export ANTHROPIC_API_KEY=...         # default provider claude (model claude-opus-5-5); --provider openai|google also exist
    pseo select   --db pseo_geo.db --niche "encanador 24h" --state PR
    pseo generate --db pseo_geo.db --niche "encanador 24h" --state PR --out pages --cache pseo-cache \
                  --concurrency 4 --max-cost-usd 2

- An unknown scope exits with status 3 before any LLM call.
- Valid answers are cached by (niche, location, prompt version); a re-run skips them.
- Every answer is validated (JSON schema, lengths, placeholders, city mentioned, language) and compared with the other
  pages of the batch; near-duplicates are regenerated. Rejected answers are retried, then reported as failed.
- `--max-cost-usd` is an estimate from token counts and per-model prices (`BatchOptions`), not a billing figure.
- Output: `pages/<country>/<state>/<city_slug>.json`, the input of the build step.

## Page packs

    pseo build --pages pages --out artifacts --base-domain pseo.ideiasemacao.com.br [--contact-url https://wa.me/55...] [--index-neighborhoods 1]

For each `pages/.../<city>.json` the build renders every page (city and neighborhoods: HTML without JavaScript, inline CSS,
canonical, Open Graph, FAQPage JSON-LD, GeoNames/OSM attribution) and its gzip variant, and writes them into one
`<niche>-<city>.pack` (format in `src/pack.h`) plus `<niche>-<city>.meta.json` (format, pages, sha256, size). The same input
always gives the same bytes. Neighborhood pages are `noindex` unless `--index-neighborhoods 1`.

## Host daemon

`pseo-hostd` serves the packs over a Unix socket (single thread, epoll, minimal HTTP/1.1).

```
pseo-hostd --artifacts DIR --socket /run/pseo/pages.sock --metrics-socket /run/pseo/metrics.sock \
           --budget-mb 128 [--allow-uid UID]
```

- Routing: `X-Pseo-Tenant` and `X-Pseo-Slug` headers set by the terminator (slug `/` or empty = city page). Missing, duplicate or malformed headers give 400, unknown tenant or slug 404, a refused pack 502, a pack that cannot be mapped 500. Only GET and HEAD.
- Pool: LRU of mapped packs bounded by `--budget-mb` of mapped bytes, which bounds the RSS. Unmapped packs are mapped again on demand.
- Safety: each pack is checked against its `.meta.json` (format, size, sha256) and its structure is bounds-checked before it is served. Never rewrite a pack in place under a running daemon; publish a new release directory (`ops/pseo-release.sh`).
- `SIGHUP` rescans the directory (new or rebuilt packs); `SIGTERM` stops.
- Metrics (Prometheus text) on the metrics socket: `curl --unix-socket /run/pseo/metrics.sock http://x/metrics`.

## Edge (Caddy)

`ops/pseo/routes.caddy` maps `https://<tenant>.<base>/<slug>` to the daemon's headers over the Unix socket; `ops/pseo/site.caddy` is the production wildcard site (DNS-01). To enable it, copy `site.caddy` into `ops/pseo/enabled/`, set `PSEO_BASE_DOMAIN`, and share the daemon's socket directory with the Caddy container (`PSEO_RUN_DIR`, mounted at `/run/pseo`). The base domain is one level below the platform's (`pseo.ideiasemacao.com.br`): a wildcard covers one label, so both wildcards coexist.

End to end test (TLS -> Caddy -> daemon, local CA): run `tools/fetch_caddy.sh`, build, then `ctest -R e2e_edge`. The pSEO base domain is `pseo.ideiasemacao.com.br`, one level below the platform wildcard.
