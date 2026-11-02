-- Opt-in gallery of published sites (openspec: add-segment-seo-pages, 2.1). Off unless the owner turns it on.
CREATE TABLE IF NOT EXISTS site_gallery (
    site_domain TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL,
    optin INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);
