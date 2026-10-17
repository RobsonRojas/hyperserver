## Context

See `proposal.md - Why`. Current state in `edge-host/src/migrations.h`:

- Each `.sql` file is executed with a single `sqlite3_exec` on a fresh connection.
- Applied versions are stored in `schema_migrations` / `schema_seeds` (by filename).
- The only tolerance for re-application is string matching `"duplicate column name"` against
  files containing `ALTER TABLE`.

## Goals / Non-Goals

**Goals:**
- Make migrations idempotent and all-or-nothing.
- Remove error-string matching in favour of inspecting the schema.
- Keep the file-based, lexically ordered migration model.

**Non-Goals:**
- Introducing a migration framework or checksum/hash validation of applied files.
- Down-migrations.

## Decisions

**Transaction per migration.** Wrap each file's statements in `BEGIN IMMEDIATE` … `COMMIT`,
and `ROLLBACK` on error. SQLite DDL is transactional, so a failed multi-statement migration
leaves no partial state. Record the version only after a successful commit.

**Explicit additive-column check.** Before executing a file, parse its `ALTER TABLE <t> ADD
COLUMN <c>` statements and skip those whose column already exists (from `PRAGMA
table_info(<t>)`), instead of matching error strings. Alternative rejected: catching the error
string (current behaviour, brittle and locale/version dependent).

**Idempotent seeds.** Run seeds in a transaction and rely on `INSERT OR IGNORE`/unique keys so
re-running does not duplicate rows.

**Fail loudly with context.** On a real error, abort startup and print the migration filename
and SQL error; silently continuing on a malformed schema is worse than not starting.

## Risks / Trade-offs

- [Some statements cannot run inside a transaction] → none are used today (no `VACUUM`/`ATTACH`);
  document the constraint for future migrations.
- [Parsing `ALTER TABLE` text is imperfect] → limited to skipping known add-column statements;
  anything unrecognised still executes normally.
- [Existing deployments where a migration half-applied] → the explicit column check makes the
  re-run succeed, repairing the drift.

## Migration Plan

1. Replace the runner; no schema or data change.
2. Restart the service; already-applied files are skipped, and any previously half-applied
   additive migration is completed by the column check.
3. Rollback: revert the binary; the schema_migrations table is unchanged in shape.

## Open Questions

None.
