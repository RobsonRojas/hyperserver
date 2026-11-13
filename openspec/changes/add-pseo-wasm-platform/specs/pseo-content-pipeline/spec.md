## ADDED Requirements

### Requirement: Batch target selection
The `pseo` CLI SHALL accept a niche and a geographic scope (country, state or city) and SHALL select municipalities and their neighborhoods from `pseo_geo.db` with a single relational query.

#### Scenario: State scope
- **WHEN** the user runs a batch for niche "encanador 24h" and state "PR"
- **THEN** the CLI lists every municipality of Paraná with its neighborhoods as generation targets

#### Scenario: Unknown scope
- **WHEN** the scope does not exist in the database
- **THEN** the CLI exits with a non-zero status and an error naming the scope, without calling any LLM

### Requirement: Concurrent LLM enrichment
For each target the CLI SHALL request unique FAQs, a contextual description and local technical data from an LLM provider (Anthropic Claude by default; OpenAI or Google AI Studio as alternatives) using a master prompt, with a configurable concurrency limit, retries with backoff and a cap on total estimated cost.

#### Scenario: Provider failure on one target
- **WHEN** the provider returns an error for one location after the configured retries
- **THEN** that target is recorded as failed, the others continue, and the summary lists the failures

#### Scenario: Resume
- **WHEN** a batch is re-run after interruption
- **THEN** targets already generated and valid are skipped

### Requirement: Structured output validation
The CLI SHALL validate each LLM response against a JSON schema (required fields, length limits, no leftover placeholders, language matching the location) and SHALL reject invalid responses instead of compiling them.

#### Scenario: Malformed response
- **WHEN** the response is not valid JSON or misses the FAQ field
- **THEN** it is retried up to the limit and then marked failed, and no page is built from it

#### Scenario: Near-duplicate content
- **WHEN** a response is nearly identical to another page of the same batch
- **THEN** it is flagged and regenerated so that pages are not thin or duplicated content

### Requirement: Page pack build
The build SHALL render the HTML template, CSS and validated JSON into static pages and write them, with their gzip variants, into one `.pack` file per tenant with a content hash, plus a `.meta.json` recording the format version, page count and sha256.

#### Scenario: Successful build
- **WHEN** a batch passes validation
- **THEN** a `.pack` and a `.meta.json` are produced per tenant, written to temporary names and renamed so a scanning daemon never sees metadata for a missing pack

#### Scenario: Reproducible build
- **WHEN** the same inputs are built twice
- **THEN** the pack content hash is identical

