-- Appeals against suspensions, DPA acceptance and incident records (openspec: add-compliance-and-abuse,
-- groups 2 and 3). Appeals are decided by someone other than the moderator who suspended the site.
CREATE TABLE IF NOT EXISTS appeals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    suspension_id INTEGER NOT NULL,
    domain TEXT NOT NULL,
    owner_id INTEGER NOT NULL,
    text TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',   -- pending | restored | upheld
    decided_by INTEGER NOT NULL DEFAULT 0,
    decision_note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    decided_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_appeals_status ON appeals (status);

CREATE TABLE IF NOT EXISTS dpa_acceptances (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    dpa_version TEXT NOT NULL,
    accepted_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS incidents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    severity TEXT NOT NULL,        -- low | medium | high | critical
    scope TEXT NOT NULL,           -- what data or services were affected
    summary TEXT NOT NULL,
    timeline TEXT NOT NULL DEFAULT '',
    actions TEXT NOT NULL DEFAULT '',
    opened_by INTEGER NOT NULL,
    opened_at TEXT NOT NULL,
    closed_at TEXT NOT NULL DEFAULT ''
);
