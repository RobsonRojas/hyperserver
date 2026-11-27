-- E-signature providers (openspec: add-e-signature-providers, 1.1).
-- One provider per site; its credentials are sealed with the site's CRM key (part "esign-creds").
CREATE TABLE IF NOT EXISTS esign_providers (
    site_domain   TEXT NOT NULL PRIMARY KEY,
    provider      TEXT NOT NULL,
    env           TEXT NOT NULL,
    creds         BLOB NOT NULL,
    pages         TEXT NOT NULL DEFAULT '["index.html"]',
    updated_epoch INTEGER NOT NULL
);

-- One row per signature request. Signer data is sealed with the site key (part "esign-signer:<id>").
CREATE TABLE IF NOT EXISTS esign_requests (
    site_domain   TEXT NOT NULL,
    id            TEXT NOT NULL,
    record_id     TEXT NOT NULL,
    form_id       TEXT NOT NULL,
    provider      TEXT NOT NULL,
    external_id   TEXT NOT NULL,
    state         TEXT NOT NULL,
    signer        BLOB NOT NULL,
    created_epoch INTEGER NOT NULL,
    updated_epoch INTEGER NOT NULL,
    attach_pending INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (site_domain, id)
);
CREATE INDEX IF NOT EXISTS idx_esign_requests_record ON esign_requests (site_domain, record_id);
CREATE INDEX IF NOT EXISTS idx_esign_requests_external ON esign_requests (provider, external_id);

-- The document the site's signature button asks visitors to sign: one PDF per site, name and content sealed with the
-- site key (parts "esign-docname" and "esign-doc").
CREATE TABLE IF NOT EXISTS esign_documents (
    site_domain   TEXT NOT NULL PRIMARY KEY,
    size          INTEGER NOT NULL,
    name          BLOB NOT NULL,
    data          BLOB NOT NULL,
    updated_epoch INTEGER NOT NULL
);
