-- Files attached to CRM records (openspec: add-two-screen-intake-template, 2.4).
-- Name and content are sealed with the site's key; the part label ("file:<id>", "fname:<id>") and the record id are in the
-- authenticated data, so a blob moved to another record or site does not open. Kind and size stay readable for listings.
CREATE TABLE IF NOT EXISTS crm_attachments (
    site_domain TEXT NOT NULL,
    id TEXT NOT NULL,
    record_id TEXT NOT NULL,
    form_id TEXT NOT NULL,
    field_key TEXT NOT NULL,
    kind TEXT NOT NULL,
    size INTEGER NOT NULL,
    created_epoch INTEGER NOT NULL,
    name BLOB NOT NULL,
    data BLOB NOT NULL,
    PRIMARY KEY (site_domain, id)
);
CREATE INDEX IF NOT EXISTS idx_crm_att_record ON crm_attachments (site_domain, record_id);
