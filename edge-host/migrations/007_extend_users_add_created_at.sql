-- Audit: account creation timestamp.
ALTER TABLE users ADD COLUMN created_at DATETIME;
