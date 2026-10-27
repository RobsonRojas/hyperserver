-- Asynchronous site generation (openspec: productionize-runtime-p1, group 4).
-- A job is one re-render of one site. Runners claim jobs in a transaction, hold a lease
-- while they work, and retry with backoff. Idempotency keys make a repeated request return
-- the same job instead of queueing another one.
CREATE TABLE IF NOT EXISTS generation_jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    site_id INTEGER NOT NULL,
    kind TEXT NOT NULL DEFAULT 'rerender',
    status TEXT NOT NULL DEFAULT 'queued',   -- queued | running | done | failed | superseded
    attempts INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 3,
    idempotency_key TEXT,
    run_after INTEGER NOT NULL DEFAULT 0,    -- unix seconds; backoff for retries
    lease_until INTEGER NOT NULL DEFAULT 0,  -- unix seconds; a running job past this is reclaimed
    release TEXT NOT NULL DEFAULT '',
    error TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_generation_jobs_idem
    ON generation_jobs (idempotency_key) WHERE idempotency_key IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_generation_jobs_queue ON generation_jobs (status, run_after);
CREATE INDEX IF NOT EXISTS idx_generation_jobs_site ON generation_jobs (site_id, status);
