## ADDED Requirements

### Requirement: Local geographic database
The system SHALL keep geographic data in a local SQLite database `pseo_geo.db` with WAL journaling enabled, containing tables `countries(id, iso_code, name)`, `states(id, country_id, code, name)`, `cities(id, state_id, ibge_code, name, slug, population)` and `neighborhoods(id, city_id, name, slug)`, and SHALL NOT call external map APIs at generation or serving time.

#### Scenario: Database is initialized
- **WHEN** the ingestion tool creates a new database
- **THEN** all four tables exist, `PRAGMA journal_mode` reports `wal`, and foreign keys link states to countries, cities to states and neighborhoods to cities

#### Scenario: No external lookup
- **WHEN** a batch resolves municipalities and neighborhoods for a state
- **THEN** the data is read only from `pseo_geo.db` and no outbound map or geocoding request is made

### Requirement: Indexes for slug lookup
The database SHALL define `idx_cities_slug` on `cities(state_id, slug)` and `idx_neighborhoods_city` on `neighborhoods(city_id, slug)`, and city slugs SHALL be unique within a state.

#### Scenario: Slug lookup uses the index
- **WHEN** a city is queried by state and slug
- **THEN** the query plan uses `idx_cities_slug`

#### Scenario: Duplicate slug in a state
- **WHEN** ingestion finds two cities of the same state producing the same slug
- **THEN** it disambiguates deterministically (for example appending the IBGE code) so that uniqueness holds

### Requirement: IBGE and GeoNames ingestion
The system SHALL provide an idempotent ingestion that loads Brazilian municipalities from IBGE (with `ibge_code`) and other countries from GeoNames, normalizing names to ASCII lowercase slugs.

#### Scenario: Re-running ingestion
- **WHEN** ingestion runs twice on the same source files
- **THEN** no duplicate rows are created and existing rows are updated in place

#### Scenario: Accented names
- **WHEN** a city is named "São José dos Pinhais"
- **THEN** its slug is `sao-jose-dos-pinhais`
