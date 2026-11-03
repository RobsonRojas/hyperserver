-- CRM module (openspec: add-crm-module). Metadata only: records live encrypted in one database file per site
-- under CRM_DATA_DIR. Keys are stored wrapped by CRM_MASTER_KEY (never the key itself).
CREATE TABLE IF NOT EXISTS crm_sites (
    site_domain TEXT PRIMARY KEY,
    enabled INTEGER NOT NULL DEFAULT 0,
    wrapped_key BLOB NOT NULL,          -- current data key
    dek_gen INTEGER NOT NULL,
    wrapped_next BLOB NOT NULL,         -- data key being rotated to, empty when no rotation is under way
    next_gen INTEGER NOT NULL DEFAULT 0,
    wrapped_prev BLOB NOT NULL,         -- previous data key, kept so a value written during a rotation stays readable
    prev_gen INTEGER NOT NULL DEFAULT 0,
    wrapped_index BLOB NOT NULL,        -- blind index key
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS crm_forms (
    id TEXT PRIMARY KEY,
    site_domain TEXT NOT NULL,
    name TEXT NOT NULL,
    version INTEGER NOT NULL,
    published INTEGER NOT NULL DEFAULT 0,
    prev_version INTEGER NOT NULL DEFAULT 0,   -- accepted until prev_until, so pages in cache keep working
    prev_until INTEGER NOT NULL DEFAULT 0,
    definition_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_crm_forms_site ON crm_forms (site_domain);

-- Digests of recent submissions (token + content): a repeat inside the window is answered but not stored again.
CREATE TABLE IF NOT EXISTS crm_recent (
    digest TEXT PRIMARY KEY,
    expires_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_crm_recent_expiry ON crm_recent (expires_at);

-- Chained audit log. Nothing in the application updates or deletes a row: a change breaks the chain.
CREATE TABLE IF NOT EXISTS crm_audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    ts_epoch INTEGER NOT NULL,
    actor TEXT NOT NULL,        -- user id, 'visitor' or 'system'
    role TEXT NOT NULL,         -- owner | admin | visitor | system
    action TEXT NOT NULL,
    site TEXT NOT NULL,
    target TEXT NOT NULL,       -- identifiers only, never a submitted value
    outcome TEXT NOT NULL,      -- ok | denied | failed | rejected
    ip_hash TEXT NOT NULL,
    detail TEXT NOT NULL,
    prev_hash TEXT NOT NULL,
    hash TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_crm_audit_site ON crm_audit (site, id);
CREATE INDEX IF NOT EXISTS idx_crm_audit_action ON crm_audit (action, id);

-- Plan versions are immutable (023_billing.sql): the internal legacy plan gets the CRM from crm_plan_allows(), not from a row.
