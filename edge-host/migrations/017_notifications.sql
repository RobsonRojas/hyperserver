-- Notification log (openspec: add-compliance-and-abuse, 1.3 and 2.3). Every attempt is recorded
-- with its outcome; message bodies are not stored, only the kind and the status.
CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,                 -- report_received | site_suspended | appeal_decided
    recipient TEXT NOT NULL,            -- e-mail address, or '' when there is none
    subject_ref TEXT NOT NULL,          -- case code or domain the message is about
    status TEXT NOT NULL,               -- sent | failed | skipped
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_notifications_ref ON notifications (subject_ref);
