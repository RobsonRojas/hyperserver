-- Coordination for more than one node (openspec: plan-scale-out, groups 4).
-- Leases with fencing: a node that takes over an expired lease gets a larger token, and a publication carrying an
-- older token is refused. Rate buckets let the limit apply across nodes that share this database.
CREATE TABLE IF NOT EXISTS locks (
    resource TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    fencing_token INTEGER NOT NULL,
    expires_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS rate_buckets (
    bucket TEXT PRIMARY KEY,
    tokens REAL NOT NULL,
    updated_ms INTEGER NOT NULL
);
