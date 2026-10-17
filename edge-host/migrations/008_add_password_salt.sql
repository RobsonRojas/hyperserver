-- Per-account password salt (hex). Nullable for legacy rows created before this
-- change. New and re-hashed accounts always store one. The salt is also embedded
-- in the stored crypt(3) setting, so verification only needs the stored hash.
-- See edge-host/src/auth.h and edge-host/src/routes.h.
ALTER TABLE users ADD COLUMN password_salt TEXT;
