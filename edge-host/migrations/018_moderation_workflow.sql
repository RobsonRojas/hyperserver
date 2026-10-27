-- Moderation workflow (openspec: add-compliance-and-abuse, groups 1-4). Case states are
-- open -> in_review -> actioned | dismissed. Every step is recorded in moderation_events; the
-- hash-chained admin_audit keeps the security-relevant ones.
CREATE TABLE IF NOT EXISTS moderation_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    case_code TEXT NOT NULL,
    actor_id INTEGER NOT NULL DEFAULT 0,
    event TEXT NOT NULL,              -- assigned | note | state | warning | dismissed | suspended | path_blocked | hold | hold_released
    detail TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_moderation_events_case ON moderation_events (case_code, id);

-- Path-level blocks: one path of a domain answers 410 Gone, the rest of the site stays online.
CREATE TABLE IF NOT EXISTS path_blocks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    domain TEXT NOT NULL,
    path TEXT NOT NULL,               -- normalised: starts with '/', no query string
    case_id INTEGER NOT NULL DEFAULT 0,
    actor_id INTEGER NOT NULL,
    reason TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    lifted_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_path_blocks_domain ON path_blocks (domain, active);

-- A legal hold keeps a case's personal data out of the retention purge while it is active.
CREATE TABLE IF NOT EXISTS legal_holds (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    case_code TEXT NOT NULL,
    reason TEXT NOT NULL,
    actor_id INTEGER NOT NULL,
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    released_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_legal_holds_case ON legal_holds (case_code, active);

-- Closure time of a case, so retention can count from when the case was closed.
ALTER TABLE abuse_cases ADD COLUMN closed_at TEXT NOT NULL DEFAULT '';
