-- CRM records move from one SQLite file per site into the platform database (openspec: migrate-sqlite-to-postgres, 4.1).
-- Every row carries its site; records stay sealed with the site's own key, so a row copied under another site
-- does not decrypt (the site is part of the authenticated data).
CREATE TABLE IF NOT EXISTS crm_records (
    site_domain TEXT NOT NULL,
    id TEXT NOT NULL,
    form_id TEXT NOT NULL,
    form_version INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    created_epoch INTEGER NOT NULL,
    expires_at INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'new',
    tags TEXT NOT NULL DEFAULT '',
    revision INTEGER NOT NULL DEFAULT 1,
    data BLOB NOT NULL,
    notes BLOB NOT NULL,
    meta BLOB NOT NULL,
    PRIMARY KEY (site_domain, id)
);
CREATE INDEX IF NOT EXISTS idx_crm_rec_created ON crm_records (site_domain, created_epoch);
CREATE INDEX IF NOT EXISTS idx_crm_rec_status ON crm_records (site_domain, status, created_epoch);
CREATE INDEX IF NOT EXISTS idx_crm_rec_form ON crm_records (site_domain, form_id, created_epoch);
CREATE INDEX IF NOT EXISTS idx_crm_rec_expiry ON crm_records (expires_at);

CREATE TABLE IF NOT EXISTS crm_rec_index (
    site_domain TEXT NOT NULL,
    record_id TEXT NOT NULL,
    field TEXT NOT NULL,
    h TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_crm_rec_index ON crm_rec_index (site_domain, field, h);
CREATE INDEX IF NOT EXISTS idx_crm_rec_index_rec ON crm_rec_index (site_domain, record_id);
