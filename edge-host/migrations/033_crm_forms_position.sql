-- Keeps the order of a site's CRM forms explicitly. SQLite listed them by rowid, which Postgres does not have
-- (openspec: migrate-sqlite-to-postgres, 2.1).
ALTER TABLE crm_forms ADD COLUMN position INTEGER NOT NULL DEFAULT 0;
