# pseo - programmatic local SEO (openspec change `add-pseo-wasm-platform`)

Status: sections 1 (geo database) and 2 (content CLI) are implemented. The Wasm build, the host daemon and the edge
configuration (sections 3 to 6) are pending.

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
