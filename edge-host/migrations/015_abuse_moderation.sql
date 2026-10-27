-- Abuse reports, moderation and suspensions (openspec: add-compliance-and-abuse, groups 1-2).
-- Reports are public and anonymous. Each one gets a case code; moderators triage the cases.
-- Suspensions make a domain answer 410 Gone. The audit trail is append-only: every row carries
-- the hash of the previous row, so an edited or deleted row breaks the chain (see abuse.h).
CREATE TABLE IF NOT EXISTS abuse_cases (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL UNIQUE,
    category TEXT NOT NULL,
    target TEXT NOT NULL,            -- domain or site name the report is about
    description TEXT NOT NULL,
    contact TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'open',       -- open | actioned | dismissed
    priority TEXT NOT NULL DEFAULT 'normal',   -- urgent | normal
    due_at INTEGER NOT NULL,                   -- unix seconds: 24 h urgent, 72 h normal
    assignee_id INTEGER NOT NULL DEFAULT 0,
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_abuse_cases_queue ON abuse_cases (status, due_at);

CREATE TABLE IF NOT EXISTS site_suspensions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    domain TEXT NOT NULL,
    reason TEXT NOT NULL,
    case_id INTEGER NOT NULL DEFAULT 0,
    actor_id INTEGER NOT NULL,
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    lifted_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_site_suspensions_domain ON site_suspensions (domain, active);

CREATE TABLE IF NOT EXISTS admin_audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    actor_id INTEGER NOT NULL,
    action TEXT NOT NULL,
    subject TEXT NOT NULL,
    detail TEXT NOT NULL,
    created_at TEXT NOT NULL,
    prev_hash TEXT NOT NULL,
    hash TEXT NOT NULL
);

INSERT INTO roles (name) SELECT 'moderator' WHERE NOT EXISTS (SELECT 1 FROM roles WHERE name = 'moderator');
