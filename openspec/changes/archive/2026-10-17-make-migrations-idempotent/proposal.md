## Why

The migration runner in `migrations.h` executes each `.sql` file over a fresh raw SQLite
connection and decides whether a failure is harmless by string-matching the error text
(`"duplicate column name"`) against the file content. That is fragile: a multi-statement
migration is not run in a transaction, so a failure part-way through can leave the schema
half-applied while the migration is not recorded, and the next boot re-runs it and fails again
with a confusing message. Seeds share the same weakness. Migrations should be idempotent and
all-or-nothing.

## What Changes

- Run each **migration in a transaction** and record it as applied only after it commits; on
  error, roll back and abort with the offending filename.
- Replace error-text matching with an explicit **"column already exists" pre-check** using the
  table schema, so additive `ALTER TABLE ... ADD COLUMN` statements are skipped cleanly.
- Apply the same transactional, idempotent handling to **seeds** (`INSERT OR IGNORE`).
- Expose whether a migration is **already applied** so re-running is a no-op.

## Capabilities

### New Capabilities

(none)

### Modified Capabilities

- `app-data-storage`: the "Database Migrations" requirement gains idempotency, atomicity and
  failure-reporting scenarios.

## Impact

- `edge-host/src/migrations.h` (transactional runner, explicit column checks).
- Migration and seed files remain `.sql`; no schema change.
- `tests/test_platform_api.py` or a focused test proving a re-run is a no-op and a failing
  migration leaves no partial state.
