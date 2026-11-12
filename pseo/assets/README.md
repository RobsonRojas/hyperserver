# pseo_geo.db (asset)

Geographic base for the pSEO module (openspec change `add-pseo-wasm-platform`): countries, states, cities and
neighborhoods. Built on 2026-11-12; the SHA-256 is in `pseo_geo.db.sha256`.

| Table | Rows | Source |
|---|---|---|
| cities (BR) | 5,571 | IBGE municipalities, population from IBGE SIDRA 6579 (estimates) |
| cities (other countries) | 31,837 | GeoNames `cities15000` |
| states (non-BR names) | | GeoNames `admin1CodesASCII` |
| neighborhoods | 55,338 in 2,363 municipalities | OpenStreetMap (Overpass), BR only |

Attribution required on published pages: GeoNames (CC-BY 4.0) and (c) OpenStreetMap contributors (ODbL).
Neighborhood coverage is partial (about 42% of the municipalities). The file is in WAL mode: open it read-only or
copy it before writing. Rebuild steps: `pseo/README.md` (ingest commands) and `pseo/tools/osm_neighborhoods.py`.
