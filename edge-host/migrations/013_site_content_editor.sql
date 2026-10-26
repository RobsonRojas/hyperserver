-- Structured content editor (openspec: add-site-content-editor).
-- content_version is the optimistic-concurrency token for the editor: a save must
-- present the version it was based on, otherwise it is rejected with 409.
-- Existing sites start at version 1.
ALTER TABLE user_sites ADD COLUMN content_version INTEGER NOT NULL DEFAULT 1;

-- Audit trail of accepted content changes. Stores field identifiers and versions,
-- never the values themselves.
CREATE TABLE IF NOT EXISTS content_audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    site_id INTEGER NOT NULL,
    actor_id INTEGER NOT NULL,
    fields_json TEXT NOT NULL,
    version INTEGER NOT NULL,
    source TEXT NOT NULL DEFAULT 'editor',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_content_audit_site ON content_audit (site_id);
