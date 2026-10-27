-- Privacy-friendly analytics (openspec: add-growth-features, group 2). Raw events hold a salted visitor
-- hash, never the IP, and are kept 48 hours. analytics_daily holds counts only.
CREATE TABLE IF NOT EXISTS analytics_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    site_domain TEXT NOT NULL,
    path TEXT NOT NULL,
    referrer_class TEXT NOT NULL,
    device_class TEXT NOT NULL,
    visitor_hash TEXT NOT NULL,
    day INTEGER NOT NULL,              -- UTC day number
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_analytics_events_site_day ON analytics_events (site_domain, day);

CREATE TABLE IF NOT EXISTS analytics_daily (
    site_domain TEXT NOT NULL,
    day INTEGER NOT NULL,
    path TEXT NOT NULL,
    referrer_class TEXT NOT NULL,
    device_class TEXT NOT NULL,
    views INTEGER NOT NULL,
    visitors INTEGER NOT NULL,         -- distinct salted hashes that day
    PRIMARY KEY (site_domain, day, path, referrer_class, device_class)
);
