# pSEO operations

Runbook for the programmatic SEO platform (openspec change `add-pseo-wasm-platform`). Commands are run from the repository
root. Design background is in `openspec/changes/add-pseo-wasm-platform/design.md`, measurements in `docs/pseo-benchmark.md`.

## Pipeline at a glance

    geo database -> select targets -> LLM content (JSON) -> build (HTML -> .pack per tenant) -> release -> pseo-hostd <- Caddy

## 0. One-time setup

    cmake -S pseo -B build-pseo -DCMAKE_BUILD_TYPE=Release && cmake --build build-pseo -j
    (cd build-pseo && ctest --output-on-failure)
    pseo/tools/fetch_caddy.sh            # optional: stock Caddy for the end-to-end test (ctest -R e2e_edge)

There is no external toolchain: the build needs only a C++20 compiler, zlib, `curl` (for the LLM) and, for the release script,
`jq`. The daemon is `build-pseo/pseo-hostd`.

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

    export ANTHROPIC_API_KEY=...         # default provider is claude; --provider openai|google need OPENAI_API_KEY|GOOGLE_API_KEY
    pseo select   --db pseo_geo.db --niche "encanador 24h" --state PR          # what would be generated, no cost
    pseo generate --db pseo_geo.db --niche "encanador 24h" --state PR --out out/pages --cache out/cache \
                  --concurrency 4 --max-cost-usd 2                            # --limit 3 for a first dry run

- `select` first: it is free and shows how many cities will be sent. An unknown scope (country, state or city) exits with status 3 before any LLM call. The cost cap is an estimate from token counts, not a billing figure.
- The batch stops when the cost cap is reached, retries with backoff, and caches answers on disk by (niche, location, prompt
  version), so an interrupted run resumes without paying twice. Change the prompt version to regenerate on purpose.
- Output is validated before it is written (shape, language, forbidden claims, near-duplicates). Rejected locations are
  listed in the run summary; nothing invalid reaches the build.
- **Review a sample by hand before publishing.** The validator catches structure and duplication, not truth: a model can
  invent local facts. The prompt forbids inventing phone numbers and regulations, but a sample read-through is the control.
- **Cost with the default model.** The provider is Claude through the Messages API (raw HTTP via `curl`; there is no C++ SDK), model
  `claude-opus-5-5` at $4 / $20 per million tokens, thinking left to the model's default. A city page uses roughly 1.5 to 3
  thousand output tokens, so a rough estimate is $0.04 to $0.07 per city and **a $2 cap covers on the order of 30 to 50
  cities**, not a state (Paraná has 399). The cap is enforced on estimated plus actual spend and the run stops cleanly when it
  is reached; cached answers are free on resume. To go further per dollar pass `--model claude-haiku-5-5` ($0.10 / $0.50, about
  forty times cheaper; quality unverified for this prompt) or `--effort low`. Compare a few pages before choosing. Unknown
  models are priced as the most expensive tier so the cap never under-counts.
- **Forecast the cost first: `pseo estimate`.** It needs no API key and calls no LLM; it prints, per model, the locations to
  generate (cities already in `--cache` are free), input tokens (from the real prompt of each city), output tokens, the total and
  the cost per page.

      pseo estimate --db pseo_geo.db --niche "encanador 24h" --state PR --cache out/cache      # compares the provider's models
      pseo estimate ... --model claude-opus-5-5 --out-tokens 1800 --provider claude|openai|google

  Output is an assumption (`--out-tokens`, default 1800, calibrated on a real run): after a `generate`, divide the printed
  `tokens_out` by the pages generated (the summary prints `per generated page`) and pass that value. Reference, niche "encanador
  24h", 1800 tokens out per page, prices of 2026-11-13: Paraná (399 cities) $0.37 with `claude-haiku-5-5`, $7.32 with
  `claude-sonnet-5-5`, $14.63 with `claude-opus-5-5`; all Brazil (5,571) $5.11, $102.18 and $204.36. Raise `--max-cost-usd` to
  match, because the default of $2 stops after about 54 cities with Opus.
- **Where the price comes from.** Provider APIs do not publish prices, so the tool resolves USD per million tokens in this order:
  `--price-in/--price-out` (both, USD per Mtok) > the public LiteLLM price table (`curl`, one fetch per run) > the copy of an
  earlier lookup in `<cache>/model-prices.json` (valid 24 h; an expired copy is still used if the lookup fails, and is labelled) >
  the built-in table. Every cost line prints the price and its source (`online`, `cache`, `flag`, `built-in`) with the date;
  `built-in` carries a warning because that value was not verified. An unknown model is priced as the most expensive tier so the
  cap never under-counts. `--offline 1` skips the lookup; `--price-source URL` points at a mirror (any URL `curl` reads). The
  table is third-party data and can lag a new model or price change: for a large batch check the price on the provider's page or
  pass it with the flags. `generate` uses the same resolved price for `--max-cost-usd`.
- API keys are passed to `curl` through a 0600 header file and never appear in process arguments or logs. A real LLM
  run has not yet been executed against this code (only simulated providers in tests): do a first run with `--limit 3`.

## 3. Build

    pseo build --pages out/pages --out build/artifacts --base-domain <base> [--contact-url https://wa.me/55...] [--index-neighborhoods 1]

Writes `<niche>-<city>.pack` (HTML and gzip of every page of the tenant) and `<niche>-<city>.meta.json` (format, page count,
sha256, size) per tenant, each through a temporary name and a rename. Builds are reproducible: the same input gives the same
hash. Never overwrite a pack in place under a running daemon (a truncated mapped file faults the process): publish a new
release directory instead, which is what `ops/pseo-release.sh` does. Neighborhood pages are `noindex,follow` unless
`--index-neighborhoods 1` is passed: the content is per city, so indexing near-identical neighborhood pages risks being
treated as doorway pages. Only enable it once neighborhoods have their own content.

## 4. Deploy

One-time host setup (the paths in the unit are a convention; adjust as needed):

    sudo useradd --system --home /var/lib/pseo pseo
    sudo install -d -o deploy -g deploy -m 0755 /var/lib/pseo           # written by the deploy user, read by the daemon
    sudo cp ops/pseo-hostd.service /etc/systemd/system/ && sudo systemctl daemon-reload
    # Caddy must reach /run/pseo/pages.sock: run it as user or group `pseo`, or in the docker setup share
    # PSEO_RUN_DIR with the daemon and keep the socket directory group-accessible.
    cp ops/pseo/site.caddy ops/pseo/enabled/       # and set PSEO_BASE_DOMAIN=pseo.ideiasemacao.com.br in the Caddy environment

Publish a build:

    ops/pseo-release.sh publish build/artifacts     # verifies every artifact, copies to releases/<id>, switches, SIGHUP
    ops/pseo-release.sh list
    sudo systemctl enable --now pseo-hostd

Every pack is checked against its metadata (sha256 and size) before it is published, and again by the daemon the first
time it serves it, followed by a bounds check of the whole file. A pack is data, not code, but keep `/var/lib/pseo`
writable only by the deploy user anyway.

Domain: tenants are served at `https://<niche>-<city>.pseo.ideiasemacao.com.br/<neighborhood>`. The pSEO wildcard sits one
level below the platform's `*.ideiasemacao.com.br` (which already exists), because a wildcard matches exactly one label;
using the platform domain itself would make Caddy refuse the duplicate site. The certificate is a separate wildcard for
`*.pseo.ideiasemacao.com.br` through ACME DNS-01 with the GoDaddy module and `DNS_API_TOKEN` the platform already uses. That
issuance has not been exercised yet (see the tasks): check `docker compose logs caddy` after the first start.

Checks after a publish:

    curl --unix-socket /run/pseo/metrics.sock http://x/metrics | grep -E 'artifacts|rejected|resident|load_fail'
    curl -sI https://<tenant>.<base>/              # expect 200, Content-Encoding only if you send Accept-Encoding: gzip

## 5. Rollback

    ops/pseo-release.sh rollback                    # points `current` at the previous release and reloads

The switch is one atomic symlink rename plus SIGHUP, so there is no window with a missing directory, and the daemon keeps
serving mapped packs during it. A tenant whose pack changed is mapped again on its next request. The script keeps
the newest `PSEO_KEEP` (default 5) releases. A rollback needs no rebuild.

## 6. Monitoring and sizing

- Metrics (Prometheus text) on the owner-only socket `/run/pseo/metrics.sock`: `pseo_pool_hits_total`, `pseo_pool_misses_total`,
  `pseo_pool_evictions_total`, `pseo_pool_resident_tenants`, `pseo_pool_resident_bytes`, `pseo_artifacts_rejected`,
  `pseo_load_failures_total`, `pseo_request_duration_seconds`. They are not yet scraped by the
  existing monitoring: add a scrape of that socket (or a small exporter) where the other metrics are collected.
- Alert on: `pseo_artifacts_rejected > 0` (a bad pack), `pseo_load_failures_total` rising (mmap failing or a
  file changing under the daemon), a falling hit rate, and a 502 rate at Caddy (daemon down).
- Sizing: `--budget-mb` is the budget of mapped pack bytes and bounds the daemon's RSS (a pack is ~145 KB for a city with
  12 neighborhoods). Measured with 3,000 tenants: 439 MB when everything is mapped, 63 MB with a 64 MB budget (69% hits under
  zipf traffic), 19 MB with 16 MB. A miss costs a few microseconds once the pack was verified; the first load of each pack
  costs ~0.5 ms (checksum). The default is 128 MB and the shipped unit uses 256 MB with `MemoryMax=512M` as a backstop. The
  page cache of the OS holds the hot files and is not counted in the budget.

## 7. Failure modes

| Symptom | Likely cause | What to do |
|---|---|---|
| 502 from Caddy for every pSEO host | daemon down or socket not reachable by Caddy | `systemctl status pseo-hostd`; check socket mode and the user/group of Caddy; other sites keep working |
| 502 for one tenant, `pseo_artifacts_rejected` > 0 | pack adulterated, truncated, structurally invalid or of another format version | read the daemon log line `refusing artifact`; rebuild and publish, or roll back |
| 500 for one tenant | the pack could not be mapped, or changed after it was verified | check `pseo_load_failures_total` and the daemon log; republish the release |
| 404 for a page that should exist | tenant or slug not in the release, or uppercase/odd characters in the URL | `ops/pseo-release.sh list`; confirm the slug in the `.meta.json` |
| 400 in the daemon log | something other than Caddy is writing to the socket | check who can open `/run/pseo/pages.sock` |
| Memory near the limit | budget too high for the host | lower `--budget-mb`; the pool unmaps the least recently used packs |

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
