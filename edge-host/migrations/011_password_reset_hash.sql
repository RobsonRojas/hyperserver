-- Password reset tokens are stored only as a SHA-256 hex digest (token_hash),
-- expire after 15 minutes and are single-use (used_at records consumption).
-- Tokens issued before this change were kept in plaintext in `token`: they are
-- invalidated here and the plaintext is cleared, so no usable secret stays at rest.
-- See edge-host/src/routes.h (handle_password_recovery, handle_password_reset).
ALTER TABLE password_resets ADD COLUMN token_hash TEXT NOT NULL DEFAULT '';
ALTER TABLE password_resets ADD COLUMN used_at TEXT NOT NULL DEFAULT '';
UPDATE password_resets SET used = 1, token = '' WHERE used = 0;
UPDATE password_resets SET token = '' WHERE token <> '';
