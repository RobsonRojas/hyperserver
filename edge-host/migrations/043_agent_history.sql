-- What the AI agent did to a site: one row per change applied, undone or discarded (openspec: site-agent-history-and-progress). The panel lists
-- it after a reload and shows the passages before and after. The rows belong to the site owner and leave with the site and the account.
-- Nothing of a visitor and no key is kept; `hunks_json` holds short passages of the owner's own page (each cut by the engine).
CREATE TABLE IF NOT EXISTS agent_history (
    site_domain   TEXT NOT NULL,
    id            TEXT NOT NULL,
    ts_epoch      INTEGER NOT NULL,
    user_id       INTEGER NOT NULL DEFAULT 0,
    kind          TEXT NOT NULL,
    source        TEXT NOT NULL DEFAULT 'ai',
    request       TEXT NOT NULL DEFAULT '',
    summary       TEXT NOT NULL DEFAULT '',
    files_json    TEXT NOT NULL DEFAULT '[]',
    hunks_json    TEXT NOT NULL DEFAULT '[]',
    warnings_json TEXT NOT NULL DEFAULT '[]',
    steps         INTEGER NOT NULL DEFAULT 0,
    cost_micros   INTEGER NOT NULL DEFAULT 0,
    undoes_id     TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (site_domain, id)
);
CREATE INDEX IF NOT EXISTS idx_agent_history_recent ON agent_history (site_domain, ts_epoch);
