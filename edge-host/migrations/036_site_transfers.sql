-- Site ownership transfer (openspec: add-site-transfer, 1.1).
-- The owner asks to hand a site to another account; a single-use token is e-mailed to the owner and typed back
-- into the transfer form to confirm. Only the SHA-256 digest of the token is stored.
CREATE TABLE IF NOT EXISTS site_transfers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    site_id INTEGER NOT NULL,
    from_user_id INTEGER NOT NULL,
    to_user_id INTEGER NOT NULL,
    token_hash TEXT NOT NULL,
    expires_at INTEGER NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL,
    completed_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_site_transfers_site ON site_transfers (site_id, status);
CREATE INDEX IF NOT EXISTS idx_site_transfers_token ON site_transfers (token_hash);
