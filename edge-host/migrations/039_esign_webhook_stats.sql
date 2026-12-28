-- Last delivery seen on a site's signature webhook, and a per-minute counter so a flood of bad deliveries is counted instead of
-- written to the audit one by one (openspec: esign-document-templates-and-automations, esign-webhooks).
CREATE TABLE IF NOT EXISTS esign_webhook_stats (
    site_domain   TEXT NOT NULL PRIMARY KEY,
    provider      TEXT NOT NULL DEFAULT '',
    last_epoch    INTEGER NOT NULL,
    last_result   TEXT NOT NULL,
    minute_epoch  INTEGER NOT NULL DEFAULT 0,
    minute_count  INTEGER NOT NULL DEFAULT 0,
    total_count   INTEGER NOT NULL DEFAULT 0
);
