-- Document templates of a site (openspec: esign-document-templates-and-automations, esign-document-templates): a Word file with {{KEY}} markers and the
-- list of fields that fill it. A template holds no personal data, so it is stored as it is; at most 20 per site, 2 MiB each.
CREATE TABLE IF NOT EXISTS esign_templates (
    site_domain   TEXT NOT NULL,
    id            TEXT NOT NULL,
    name          TEXT NOT NULL,
    fields_json   TEXT NOT NULL,
    docx          BLOB NOT NULL,
    updated_epoch INTEGER NOT NULL,
    PRIMARY KEY (site_domain, id)
);
