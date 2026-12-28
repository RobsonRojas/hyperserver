-- Automations that follow a signature request (openspec: esign-document-templates-and-automations, esign-automations): what to do when a
-- request is signed, refused or expired, and a reminder for the ones still waiting. `runs` has one row per (request, automation, event):
-- the row is claimed before the action runs, so a webhook and the periodic check seeing the same change run it only once.
CREATE TABLE IF NOT EXISTS esign_automations (
    site_domain   TEXT NOT NULL,
    id            TEXT NOT NULL,
    event         TEXT NOT NULL,
    action        TEXT NOT NULL,
    params_json   TEXT NOT NULL,
    enabled       INTEGER NOT NULL DEFAULT 1,
    updated_epoch INTEGER NOT NULL,
    PRIMARY KEY (site_domain, id)
);
CREATE TABLE IF NOT EXISTS esign_automation_runs (
    site_domain   TEXT NOT NULL,
    request_id    TEXT NOT NULL,
    automation_id TEXT NOT NULL,
    event         TEXT NOT NULL,
    action        TEXT NOT NULL,
    ts_epoch      INTEGER NOT NULL,
    outcome       TEXT NOT NULL,
    PRIMARY KEY (site_domain, request_id, automation_id, event)
);
CREATE INDEX IF NOT EXISTS idx_esign_runs_recent ON esign_automation_runs (site_domain, ts_epoch);
-- The signing link is kept sealed so a reminder can carry it; the other three columns drive the reminders.
ALTER TABLE esign_requests ADD COLUMN sign_url BLOB;
ALTER TABLE esign_requests ADD COLUMN reminders_sent INTEGER NOT NULL DEFAULT 0;
ALTER TABLE esign_requests ADD COLUMN last_reminder_epoch INTEGER NOT NULL DEFAULT 0;
ALTER TABLE esign_requests ADD COLUMN unsubscribed INTEGER NOT NULL DEFAULT 0;
