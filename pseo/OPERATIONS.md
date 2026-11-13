# pSEO operations

Runbook for the programmatic SEO platform (openspec change `add-pseo-wasm-platform`). Commands are run from the repository
root. Design background is in `openspec/changes/add-pseo-wasm-platform/design.md`, measurements in `docs/pseo-benchmark.md`.

## Pipeline at a glance

    geo database -> select targets -> LLM content (JSON) -> build (HTML -> wasm -> .cwasm) -> release -> pseo-hostd <- Caddy

## 0. One-time setup

    cmake -S pseo -B build-pseo -DCMAKE_BUILD_TYPE=Release && cmake --build build-pseo -j
    pseo/tools/fetch_toolchain.sh        # Wasmtime 50.0.1 and wasi-sdk 34 into pseo/third_party (git-ignored)
    (cd build-pseo && ctest --output-on-failure)

The Wasmtime version is pinned: a `.cwasm` only loads in the exact version that compiled it. To upgrade, change `WASMTIME` in
`fetch_toolchain.sh`, rebuild the daemon and rebuild every artifact (the daemon refuses artifacts from another version).

## 1. Geo database (ingestion)

The database `pseo/assets/pseo_geo.db` is a repository asset (Git LFS, see `pseo/assets/README.md`); you only need to
re-ingest to refresh the data. Ingestion is idempotent and runs in one transaction: re-running never duplicates rows and
never changes the slug of an existing city.

    pseo init-db --db pseo_geo.db
    python3 -I pseo/tools/ibge_municipios.py pseo/data/municipios.csv   # IBGE API + SIDRA 6579, fails rather than write a partial file
    pseo ingest-ibge --db pseo_geo.db --file municipios.csv            # codigo_ibge;nome;uf;populacao
    pseo ingest-geonames --db pseo_geo.db --file cities15000.txt       # BR rows are skipped: IBGE wins
    pseo ingest-admin1 --db pseo_geo.db --file admin1CodesASCII.txt    # readable state names outside BR
    python3 pseo/tools/osm_neighborhoods.py pseo_geo.db pseo/data/bairros.csv      # OpenStreetMap via Overpass, slow, resumable
    pseo ingest-neighborhoods --db pseo_geo.db --file pseo/data/bairros.csv        # pais;uf;cidade_slug;bairro

Inputs: `cities15000.txt` and `admin1CodesASCII.txt` are the GeoNames dumps (download.geonames.org). `municipios.csv` is
built by `pseo/tools/ibge_municipios.py` from the IBGE localities API plus SIDRA table 6579 (resident population estimate,
newest period published). The script refuses to write a file with fewer than 5,500 municipalities or less than 99% with
population. The OSM step needs the database first, because it takes city slugs from it.

Neighborhood coverage is partial (about 42% of the municipalities have any). After refreshing, commit the new `.db` and its
`.sha256`. A fresh clone needs `git lfs pull` to get the real file.

## 2. Content batch (LLM)

    export OPENAI_API_KEY=...            # or GOOGLE_API_KEY for the Google provider
    pseo select   --db pseo_geo.db --niche "encanador 24h" --state PR          # what would be generated, no cost
    pseo generate --db pseo_geo.db --niche "encanador 24h" --state PR --out out/pages --cache out/cache \
                  --provider openai --concurrency 4 --max-cost-usd 5          # --limit 3 for a first dry run

- `select` first: it is free and shows how many cities will be sent. An unknown scope (country, state or city) exits with status 3 before any LLM call. The cost cap is an estimate from token counts, not a billing figure.
- The batch stops when the cost cap is reached, retries with backoff, and caches answers on disk by (niche, location, prompt
  version), so an interrupted run resumes without paying twice. Change the prompt version to regenerate on purpose.
- Output is validated before it is written (shape, language, forbidden claims, near-duplicates). Rejected locations are
  listed in the run summary; nothing invalid reaches the build.
- **Review a sample by hand before publishing.** The validator catches structure and duplication, not truth: a model can
  invent local facts. The prompt forbids inventing phone numbers and regulations, but a sample read-through is the control.
- API keys are passed to `curl` through a 0600 header file and never appear in process arguments or logs. A real LLM
  run has not yet been executed against this code (only simulated providers in tests): do a first run with `--limit 3`.

## 3. Build

    pseo build --pages out/pages --out build/artifacts --base-domain <base> [--contact-url https://wa.me/55...] [--index-neighborhoods 1]

Writes `<niche>-<city>.cwasm` and `<niche>-<city>.meta.json` (hashes, ABI, Wasmtime version, flags) per tenant. Builds are
reproducible: the same input gives the same hash. Neighborhood pages are `noindex,follow` unless
`--index-neighborhoods 1` is passed: the content is per city, so indexing near-identical neighborhood pages risks being
treated as doorway pages. Only enable it once neighborhoods have their own content.

## 4. Deploy

One-time host setup (the paths in the unit are a convention; adjust as needed):

    sudo useradd --system --home /var/lib/pseo pseo
    sudo install -d -o deploy -g deploy -m 0755 /var/lib/pseo           # written by the deploy user, read by the daemon
    sudo cp ops/pseo-hostd.service /etc/systemd/system/ && sudo systemctl daemon-reload
    # Caddy must reach /run/pseo/pages.sock: run it as user or group `pseo`, or in the docker setup share
    # PSEO_RUN_DIR with the daemon and keep the socket directory group-accessible.
    cp ops/pseo/site.caddy ops/pseo/enabled/       # then set PSEO_BASE_DOMAIN (see ops/pseo/site.caddy)

Publish a build:

    ops/pseo-release.sh publish build/artifacts     # verifies every artifact, copies to releases/<id>, switches, SIGHUP
    ops/pseo-release.sh list
    sudo systemctl enable --now pseo-hostd

Every artifact is checked against its metadata (sha256 and size) before it is published, and again by the daemon before
Wasmtime loads it, because a `.cwasm` is native code. **Keep `/var/lib/pseo` writable only by the deploy user.**

Checks after a publish:

    curl --unix-socket /run/pseo/metrics.sock http://x/metrics | grep -E 'artifacts|rejected|resident|traps'
    curl -sI https://<tenant>.<base>/              # expect 200, Content-Encoding only if you send Accept-Encoding: gzip

## 5. Rollback

    ops/pseo-release.sh rollback                    # points `current` at the previous release and reloads

The switch is one atomic symlink rename plus SIGHUP, so there is no window with a missing directory, and the daemon keeps
serving resident instances during it. A tenant whose artifact changed is reloaded on its next request. The script keeps
the newest `PSEO_KEEP` (default 5) releases. A rollback needs no rebuild.

## 6. Monitoring and sizing

- Metrics (Prometheus text) on the owner-only socket `/run/pseo/metrics.sock`: `pseo_pool_hits_total`, `pseo_pool_misses_total`,
  `pseo_pool_evictions_total`, `pseo_pool_resident_instances`, `pseo_pool_resident_bytes`, `pseo_artifacts_rejected`,
  `pseo_instance_traps_total`, `pseo_load_failures_total`, `pseo_request_duration_seconds`. They are not yet scraped by the
  existing monitoring: add a scrape of that socket (or a small exporter) where the other metrics are collected.
- Alert on: `pseo_artifacts_rejected > 0` (a bad or incompatible artifact), `pseo_instance_traps_total` rising (a runaway
  or corrupt module), a falling hit rate, and a 502 rate at Caddy (daemon down).
- Sizing: with the default budget, plan ~270 KB of resident memory per active tenant and ~0.6 ms to load a tenant that is
  not resident. At 3,000 tenants all resident the daemon uses ~800 MB: on a 1 GB host set `--budget-mb` so the pool evicts
  (the shipped unit uses 512) and keep `MemoryMax` as a backstop. Do not set an address-space limit: Wasmtime reserves
  10+ GB of virtual space.

## 7. Failure modes

| Symptom | Likely cause | What to do |
|---|---|---|
| 502 from Caddy for every pSEO host | daemon down or socket not reachable by Caddy | `systemctl status pseo-hostd`; check socket mode and the user/group of Caddy; other sites keep working |
| 502 for one tenant, `pseo_artifacts_rejected` > 0 | artifact adulterated, truncated, or built by another Wasmtime | read the daemon log line `refusing artifact`; rebuild and publish, or roll back |
| 500 for one tenant | the module trapped or ran out of fuel; the instance was dropped | check `pseo_instance_traps_total`; rebuild that tenant |
| 404 for a page that should exist | tenant or slug not in the release, or uppercase/odd characters in the URL | `ops/pseo-release.sh list`; confirm the slug in the `.meta.json` |
| 400 in the daemon log | something other than Caddy is writing to the socket | check who can open `/run/pseo/pages.sock` |
| Memory near the limit | budget too high for the host | lower `--budget-mb`; the pool evicts the least recently used |

## 8. Data attribution and licenses

The pages and the database use third-party data with attribution requirements.

- **GeoNames** (cities and state names outside Brazil): CC BY 4.0. Credit is mandatory and is printed in the footer of every
  generated page (see `src/render.h`: "Location data: GeoNames (CC BY 4.0) and © OpenStreetMap contributors (ODbL)", localized
  in pt, en, es and fr). Do not remove or hide it.
- **OpenStreetMap** (Brazilian neighborhoods): ODbL 1.0. The same footer credits "© OpenStreetMap contributors". ODbL also
  has a share-alike rule for a *derived database* that is publicly distributed: `pseo/assets/pseo_geo.db` contains OSM-derived
  neighborhood rows, so if this repository or that file is ever made public, the database must be offered under ODbL with
  attribution. Keep it in a private repository unless that is decided on purpose. (This is a pointer to the license, not
  legal advice.)
- **IBGE** (municipalities and population): public data from the Brazilian government; cite IBGE as the source (done in the
  footer in Portuguese).
- The overall footer text is generated per page language; if you add a language, add the credit in the same commit.
