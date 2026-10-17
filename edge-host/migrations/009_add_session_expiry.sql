-- Session expiry (unix epoch seconds). Rows written before this change have no
-- value and are treated as already expired, so all pre-existing sessions are
-- invalidated once. See edge-host/src/routes.h.
ALTER TABLE sessions ADD COLUMN expires_at INTEGER;
