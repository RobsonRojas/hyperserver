## 1. Transactional Runner

- [ ] 1.1 Wrap each migration in `BEGIN IMMEDIATE`/`COMMIT` with `ROLLBACK` on error
- [ ] 1.2 Record the version in `schema_migrations` only after a successful commit
- [ ] 1.3 Abort startup with the migration filename and SQL error on real failure

## 2. Explicit Column Checks

- [ ] 2.1 Parse `ALTER TABLE ... ADD COLUMN` statements and skip columns that already exist
- [ ] 2.2 Remove the `"duplicate column name"` string-matching logic

## 3. Idempotent Seeds

- [ ] 3.1 Wrap seeds in a transaction
- [ ] 3.2 Use `INSERT OR IGNORE`/unique keys so re-running does not duplicate rows

## 4. Tests

- [ ] 4.1 Test that starting twice runs migrations once and changes nothing the second time
- [ ] 4.2 Test that an additive column already present is tolerated
- [ ] 4.3 Test that a failing migration rolls back and is not recorded
- [ ] 4.4 Run `tests/test_platform_api.py` and `openspec validate --strict`
