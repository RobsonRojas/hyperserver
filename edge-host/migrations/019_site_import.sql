-- Site import previews (openspec: add-site-migration-import, groups 3 and 6).
-- A preview keeps the facts extracted from the fetched page, never the raw HTML. It belongs to one
-- user, expires after 30 minutes, and is consumed by the create step.
CREATE TABLE IF NOT EXISTS import_previews (
    token TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL,
    source_url TEXT NOT NULL,
    source_host TEXT NOT NULL,
    facts_json TEXT NOT NULL,
    expires_at INTEGER NOT NULL,       -- unix seconds
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_import_previews_expiry ON import_previews (expires_at);
