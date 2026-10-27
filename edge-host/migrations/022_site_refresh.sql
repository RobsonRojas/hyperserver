-- Re-render requests after a custom domain is verified or revoked (openspec: add-growth-features, 3.5).
-- Written by the master and the workers (no fork there); processed by a runner, which re-renders the site.
CREATE TABLE IF NOT EXISTS site_refresh (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    site_domain TEXT NOT NULL,
    custom_domain TEXT NOT NULL,
    action TEXT NOT NULL,              -- verified | revoked
    status TEXT NOT NULL DEFAULT 'pending',   -- pending | done | failed
    attempts INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_site_refresh_pending ON site_refresh (status, id);
