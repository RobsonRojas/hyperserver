-- Monthly site report e-mails (openspec: add-monthly-site-report, 1.1). Additive.
-- One row per site and month: the UNIQUE key is what keeps the job from sending twice.
CREATE TABLE IF NOT EXISTS report_sends (
    site_domain TEXT NOT NULL,
    month TEXT NOT NULL,                 -- YYYY-MM covered by the report
    status TEXT NOT NULL CHECK (status IN ('pending', 'sent', 'skipped', 'failed')),
    kind TEXT NOT NULL DEFAULT 'full',   -- full | short
    attempts INTEGER NOT NULL DEFAULT 0,
    sent_at TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    PRIMARY KEY (site_domain, month)
);

CREATE TABLE IF NOT EXISTS site_report_optout (
    site_domain TEXT PRIMARY KEY,
    optout_at TEXT NOT NULL
);
