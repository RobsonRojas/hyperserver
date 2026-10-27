-- Lead forms (openspec: add-growth-features, group 1). Settings are published into the site data by the
-- engine; this table is the edge's copy, used to validate submissions. Leads and their notification outbox
-- are written in one transaction. Retention is an absolute time (expires_at) set when the lead arrives.
CREATE TABLE IF NOT EXISTS form_settings (
    site_domain TEXT PRIMARY KEY,
    enabled INTEGER NOT NULL DEFAULT 0,
    fields_json TEXT NOT NULL,
    required_json TEXT NOT NULL,
    consent_text TEXT NOT NULL,
    consent_version TEXT NOT NULL,
    notify_email TEXT NOT NULL,
    retention_days INTEGER NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS leads (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    site_domain TEXT NOT NULL,
    name TEXT NOT NULL DEFAULT '',
    email TEXT NOT NULL DEFAULT '',
    phone TEXT NOT NULL DEFAULT '',
    message TEXT NOT NULL DEFAULT '',
    consent_text TEXT NOT NULL,
    consent_version TEXT NOT NULL,
    source_page TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'new',   -- new | read | archived
    created_at TEXT NOT NULL,
    expires_at INTEGER NOT NULL           -- unix seconds: created + retention
);
CREATE INDEX IF NOT EXISTS idx_leads_site ON leads (site_domain, status, id);
CREATE INDEX IF NOT EXISTS idx_leads_expiry ON leads (expires_at);

-- The notification carries no lead data: the owner is told a new lead exists and opens the panel.
CREATE TABLE IF NOT EXISTS email_outbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lead_id INTEGER NOT NULL,
    recipient TEXT NOT NULL,
    subject TEXT NOT NULL,
    body TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',   -- pending | sent | failed
    attempts INTEGER NOT NULL DEFAULT 0,
    next_attempt_at INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    sent_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_email_outbox_due ON email_outbox (status, next_attempt_at);
