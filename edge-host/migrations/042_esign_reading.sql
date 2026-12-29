-- Reading of personal documents (CNH, CRLV, cartão CNPJ, QSA) for the forms of a site (openspec: ai-edit-reaches-desmultado-quality,
-- platform-document-reading). Off by default for every site. No image and no value that was read is kept anywhere: only how many
-- reads were made this month and what they cost, and the recent attempts of each visitor (a hash of the address) to limit them.
CREATE TABLE IF NOT EXISTS esign_reading (
    site_domain TEXT PRIMARY KEY,
    enabled     INTEGER NOT NULL DEFAULT 0,
    month       TEXT NOT NULL DEFAULT '',
    reads       INTEGER NOT NULL DEFAULT 0,
    cost_micros INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS esign_read_log (
    site_domain TEXT NOT NULL,
    ip_hash     TEXT NOT NULL,
    ts_epoch    INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_esign_read_log ON esign_read_log (site_domain, ip_hash, ts_epoch);
