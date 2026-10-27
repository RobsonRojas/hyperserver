-- Billing foundation (openspec: add-billing-and-reseller, groups 1.1 and 1.2).
-- Money is stored in cents with a currency; periods are UTC. A published plan version is immutable: a
-- subscriber keeps the limits they bought. Invoices are immutable once issued.

-- Account hierarchy: a direct account or an agency that owns sub-accounts.
ALTER TABLE users ADD COLUMN account_type TEXT NOT NULL DEFAULT 'direct';   -- direct | agency
ALTER TABLE users ADD COLUMN parent_account_id INTEGER NOT NULL DEFAULT 0;   -- 0 = no agency

CREATE TABLE IF NOT EXISTS plans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL UNIQUE,            -- legacy | starter | pro | ...
    name TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS plan_versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    plan_id INTEGER NOT NULL REFERENCES plans (id),
    version INTEGER NOT NULL,
    price_cents INTEGER NOT NULL,
    currency TEXT NOT NULL DEFAULT 'BRL',
    period_days INTEGER NOT NULL,         -- 0 = no billing period (legacy)
    limits_json TEXT NOT NULL,            -- {"sites": 3, ...}; a missing key means no limit
    features_json TEXT NOT NULL,          -- {"custom_domains": true, ...}
    published_at TEXT NOT NULL,
    UNIQUE (plan_id, version)
);
CREATE TRIGGER IF NOT EXISTS plan_versions_no_update BEFORE UPDATE ON plan_versions
BEGIN SELECT RAISE(ABORT, 'plan versions are immutable'); END;
CREATE TRIGGER IF NOT EXISTS plan_versions_no_delete BEFORE DELETE ON plan_versions
BEGIN SELECT RAISE(ABORT, 'plan versions are immutable'); END;

CREATE TABLE IF NOT EXISTS subscriptions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL,
    plan_version_id INTEGER NOT NULL REFERENCES plan_versions (id),
    status TEXT NOT NULL CHECK (status IN ('trialing', 'active', 'past_due', 'suspended', 'canceled')),
    period_start TEXT NOT NULL,
    period_end TEXT NOT NULL,
    grace_until TEXT NOT NULL DEFAULT '',
    provider TEXT NOT NULL DEFAULT 'none',          -- none | stripe
    provider_subscription_id TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_subscriptions_account ON subscriptions (account_id, status);

CREATE TABLE IF NOT EXISTS invoices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL,
    subscription_id INTEGER NOT NULL REFERENCES subscriptions (id),
    amount_cents INTEGER NOT NULL,
    currency TEXT NOT NULL,
    period_start TEXT NOT NULL,
    period_end TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('open', 'paid', 'void', 'uncollectible')),
    provider_invoice_id TEXT NOT NULL DEFAULT '',
    issued_at TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS invoices_no_delete BEFORE DELETE ON invoices
BEGIN SELECT RAISE(ABORT, 'invoices are immutable'); END;
CREATE TRIGGER IF NOT EXISTS invoices_amounts_fixed BEFORE UPDATE OF amount_cents, currency, period_start, period_end, subscription_id ON invoices
BEGIN SELECT RAISE(ABORT, 'invoice amounts and periods are immutable'); END;

CREATE TABLE IF NOT EXISTS payments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_id INTEGER NOT NULL REFERENCES invoices (id),
    provider TEXT NOT NULL,
    provider_payment_id TEXT NOT NULL UNIQUE,
    amount_cents INTEGER NOT NULL,
    method TEXT NOT NULL CHECK (method IN ('card', 'pix')),
    status TEXT NOT NULL,                 -- pending | succeeded | failed | expired | refunded
    created_at TEXT NOT NULL
);

-- Raw provider events, stored before processing. A duplicate provider_event_id is ignored.
CREATE TABLE IF NOT EXISTS billing_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    provider TEXT NOT NULL,
    provider_event_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    received_at TEXT NOT NULL,
    applied_at TEXT NOT NULL DEFAULT '',
    UNIQUE (provider, provider_event_id)
);

CREATE TABLE IF NOT EXISTS usage_counters (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL,
    metric TEXT NOT NULL,                 -- sites | custom_domains | ai_customizations | form_leads | bandwidth_bytes | storage_bytes
    cycle_start TEXT NOT NULL,
    value INTEGER NOT NULL DEFAULT 0,
    UNIQUE (account_id, metric, cycle_start)
);

CREATE TABLE IF NOT EXISTS entitlements_snapshot (
    account_id INTEGER PRIMARY KEY,
    snapshot_json TEXT NOT NULL,
    source_version TEXT NOT NULL,         -- subscription id and plan version the snapshot came from
    computed_at TEXT NOT NULL
);

-- Backfill (1.2): every existing account is a direct account on the internal legacy plan, with no charge.
INSERT INTO plans (code, name, created_at)
SELECT 'legacy', 'Legado (sem cobrança)', datetime('now')
WHERE NOT EXISTS (SELECT 1 FROM plans WHERE code = 'legacy');

INSERT INTO plan_versions (plan_id, version, price_cents, currency, period_days, limits_json, features_json, published_at)
SELECT p.id, 1, 0, 'BRL', 0, '{}', '{"custom_domains": true, "form_leads": true, "ai_customizations": true}', datetime('now')
FROM plans p
WHERE p.code = 'legacy' AND NOT EXISTS (SELECT 1 FROM plan_versions v WHERE v.plan_id = p.id AND v.version = 1);

INSERT INTO subscriptions (account_id, plan_version_id, status, period_start, period_end, provider, created_at, updated_at)
SELECT u.id, v.id, 'active', datetime('now'), '9999-12-31 23:59:59', 'none', datetime('now'), datetime('now')
FROM users u
JOIN plans p ON p.code = 'legacy'
JOIN plan_versions v ON v.plan_id = p.id AND v.version = 1
WHERE NOT EXISTS (SELECT 1 FROM subscriptions s WHERE s.account_id = u.id);
