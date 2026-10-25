-- Custom-domain ownership verification (see edge-host/src/domain_verify.h).
-- Bindings start pending and are served only after a TXT record proves control.
-- Bindings that existed before this migration are legacy: grace_until = 1 is a
-- sentinel that routes::start_legacy_grace replaces with a real deadline on the
-- next boot, so the grace period is set by DOMAIN_VERIFICATION_GRACE_DAYS.
ALTER TABLE custom_domains ADD COLUMN verification_status TEXT NOT NULL DEFAULT 'pending';
ALTER TABLE custom_domains ADD COLUMN verification_token TEXT NOT NULL DEFAULT '';
ALTER TABLE custom_domains ADD COLUMN verification_method TEXT NOT NULL DEFAULT 'dns_txt';
ALTER TABLE custom_domains ADD COLUMN verified_at TEXT NOT NULL DEFAULT '';
ALTER TABLE custom_domains ADD COLUMN last_checked_at TEXT NOT NULL DEFAULT '';
ALTER TABLE custom_domains ADD COLUMN grace_until INTEGER NOT NULL DEFAULT 0;

-- Backfill: rows created before the status column existed are pending legacy bindings.
UPDATE custom_domains SET verification_status = 'pending' WHERE verification_status = '';
UPDATE custom_domains SET grace_until = 1 WHERE grace_until = 0;

CREATE INDEX IF NOT EXISTS idx_custom_domains_status ON custom_domains (verification_status);

-- Audit trail for administrative overrides and verification outcomes.
CREATE TABLE IF NOT EXISTS domain_audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    domain TEXT NOT NULL,
    action TEXT NOT NULL,
    actor_user_id INTEGER NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
