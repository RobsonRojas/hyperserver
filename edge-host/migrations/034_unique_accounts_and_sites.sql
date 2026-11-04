-- The platform tables were created by the ORM without the UNIQUE the first migration declares, so two concurrent
-- requests could both pass a "does it exist?" check and both insert (openspec: migrate-sqlite-to-postgres, 6.4).
-- The database now decides. If this migration fails, the message names duplicate rows that already exist in the data:
-- resolve them (docs/postgres-cutover.md, "Duplicate accounts") and start again; the migration is not recorded.
CREATE UNIQUE INDEX IF NOT EXISTS idx_users_username ON users (username);
CREATE UNIQUE INDEX IF NOT EXISTS idx_users_email ON users (email) WHERE email <> '';
CREATE UNIQUE INDEX IF NOT EXISTS idx_user_sites_domain ON user_sites (domain);
