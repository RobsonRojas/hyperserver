-- Base roles. INSERT OR IGNORE keeps re-runs from duplicating rows: the ids are
-- fixed so the primary key rejects rows that already exist.
INSERT OR IGNORE INTO roles (id, name) VALUES (1, 'admin');
INSERT OR IGNORE INTO roles (id, name) VALUES (2, 'user');
