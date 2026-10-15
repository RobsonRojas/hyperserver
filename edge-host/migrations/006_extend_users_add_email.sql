-- LGPD: contact + audit fields on the user record.
-- Additive ALTER; re-runs where the column already exists (applied by
-- db.sync_schema()) are tolerated by the migration runner.
ALTER TABLE users ADD COLUMN email TEXT;
