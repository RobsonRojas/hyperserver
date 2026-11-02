-- Hardening round (openspec: fix-stripe-webhook-event-ordering, complete-referral-lifecycle,
-- enforce-csp-policy, reduce-site-screen-load-cost). Additive, except the referrals table, which is rebuilt
-- to widen its status list (SQLite cannot alter a CHECK constraint).
ALTER TABLE billing_events ADD COLUMN attempts INTEGER NOT NULL DEFAULT 0;
ALTER TABLE billing_events ADD COLUMN note TEXT NOT NULL DEFAULT '';

CREATE TABLE referrals_rebuilt (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    referrer_id INTEGER NOT NULL,
    referred_id INTEGER NOT NULL UNIQUE,
    code TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending', 'rewarded', 'review', 'capped', 'rejected', 'reversed')),
    reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    rewarded_at TEXT NOT NULL DEFAULT '',
    reward_invoice TEXT NOT NULL DEFAULT ''
);
INSERT INTO referrals_rebuilt (id, referrer_id, referred_id, code, status, reason, created_at, rewarded_at)
    SELECT id, referrer_id, referred_id, code, status, reason, created_at, rewarded_at FROM referrals;
DROP TABLE referrals;
ALTER TABLE referrals_rebuilt RENAME TO referrals;
CREATE INDEX IF NOT EXISTS idx_referrals_referrer ON referrals (referrer_id, status);
CREATE UNIQUE INDEX IF NOT EXISTS idx_credits_once ON credits (referral_id, reason) WHERE referral_id <> 0;

-- Hash of the card fingerprint seen on an account payments, never the fingerprint itself.
CREATE TABLE IF NOT EXISTS account_cards (
    account_id INTEGER PRIMARY KEY,
    card_hash TEXT NOT NULL,
    created_at TEXT NOT NULL
);

-- Aggregate CSP violation counts: directive and blocked origin only, no URLs, agents or visitors.
CREATE TABLE IF NOT EXISTS csp_reports (
    directive TEXT NOT NULL,
    origin TEXT NOT NULL,
    count INTEGER NOT NULL DEFAULT 0,
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    PRIMARY KEY (directive, origin)
);

-- Read-through copy of a site's settings summary, valid while the site's index page has the same mtime.
CREATE TABLE IF NOT EXISTS site_settings_cache (
    site_domain TEXT PRIMARY KEY,
    data_mtime INTEGER NOT NULL,
    json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
