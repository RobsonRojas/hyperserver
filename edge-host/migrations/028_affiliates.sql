-- Affiliate program (openspec: add-affiliate-program, 1.1). Additive.
CREATE TABLE IF NOT EXISTS affiliates (
    user_id INTEGER PRIMARY KEY,
    status TEXT NOT NULL CHECK (status IN ('pending', 'approved', 'rejected')),
    code TEXT NOT NULL DEFAULT '',                 -- set on approval; the link only works while approved
    applied_at TEXT NOT NULL,
    decided_at TEXT NOT NULL DEFAULT '',
    decided_by INTEGER NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_affiliates_code ON affiliates (code) WHERE code <> '';

-- First attribution wins and never changes.
CREATE TABLE IF NOT EXISTS affiliate_attributions (
    referred_id INTEGER PRIMARY KEY,
    affiliate_id INTEGER NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_affiliate_attr_affiliate ON affiliate_attributions (affiliate_id);

-- Ledger: one commission per paid invoice and one reversal per refunded invoice (negative amount).
CREATE TABLE IF NOT EXISTS commissions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    affiliate_id INTEGER NOT NULL,
    referred_id INTEGER NOT NULL,
    provider_invoice_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('commission', 'reversal')),
    amount_cents INTEGER NOT NULL,
    month TEXT NOT NULL,                           -- YYYY-MM the entry belongs to
    created_at TEXT NOT NULL,
    UNIQUE (provider_invoice_id, kind)
);
CREATE INDEX IF NOT EXISTS idx_commissions_affiliate ON commissions (affiliate_id, month);

-- Monthly closing; payment is made by hand and recorded here with its reference.
CREATE TABLE IF NOT EXISTS affiliate_payouts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    affiliate_id INTEGER NOT NULL,
    month TEXT NOT NULL,
    amount_cents INTEGER NOT NULL,
    reference TEXT NOT NULL DEFAULT '',
    closed_at TEXT NOT NULL,
    paid_at TEXT NOT NULL DEFAULT '',
    UNIQUE (affiliate_id, month)
);
