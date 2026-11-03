## ADDED Requirements

### Requirement: Encryption at Rest
The system SHALL encrypt every personal value of a CRM record (all submitted field values, notes, and the visitor's user agent and source page) with an authenticated cipher (AES-256-GCM) before it is written to disk. Each encryption SHALL use a fresh random nonce, and the authenticated context SHALL bind the site, the form and the record so that a ciphertext moved to another record or site fails to decrypt. No personal value SHALL be written to disk, to a log or to a temporary file in clear text. A ciphertext that fails authentication SHALL be treated as corrupted, SHALL NOT be returned and SHALL be reported to the audit log.

#### Scenario: Stored values are not readable
- **WHEN** the database file of a site is inspected directly
- **THEN** no submitted value appears in clear text

#### Scenario: Ciphertext cannot be moved
- **WHEN** the ciphertext of one record is copied into another record or another site's database
- **THEN** decryption fails and nothing is returned

#### Scenario: Tampered ciphertext
- **WHEN** a stored ciphertext is modified
- **THEN** reading it fails authentication, no data is returned and the failure is recorded

### Requirement: Envelope Key Hierarchy
The system SHALL use one random data key per site, stored only in encrypted form (wrapped) under a master key supplied through the environment (`CRM_MASTER_KEY`, 32 random bytes). The master key SHALL NOT be written to the database, to logs or to backups produced by the platform. Each wrapped key and each ciphertext SHALL carry the version of the master key that produced it, so several versions can be valid during a rotation. The platform SHALL refuse to start the CRM when the master key is missing, malformed or shorter than required.

#### Scenario: Data key is created on first use
- **WHEN** a site enables the CRM for the first time
- **THEN** a random data key is generated, wrapped under the current master key and stored with its key version

#### Scenario: Master key never persisted
- **WHEN** the databases and logs of the platform are inspected
- **THEN** the master key does not appear in any of them

#### Scenario: Weak or missing master key
- **WHEN** the master key is absent or is not 32 bytes
- **THEN** the CRM is not started and the reason is reported at startup

### Requirement: Blind Indexes for Search
The system SHALL support exact search on designated fields (e-mail, phone and fields the owner marks searchable) through a blind index: a keyed hash (HMAC-SHA-256) of the normalized value, keyed per site, stored next to the record. The raw value SHALL NOT be derivable from the index without the site's key. Free-text search over other fields SHALL decrypt in memory, within a bounded number of records per request, and SHALL never write the decrypted values anywhere.

#### Scenario: Exact search by e-mail
- **WHEN** an owner searches for an e-mail address
- **THEN** the system finds the matching records through the blind index without decrypting unrelated records

#### Scenario: Index is per site
- **WHEN** the same e-mail exists in two sites
- **THEN** the two blind index values differ

#### Scenario: Bounded free-text search
- **WHEN** a free-text search would scan more records than the limit
- **THEN** the system answers with the records found within the limit and tells the caller that the search was truncated

### Requirement: Per-Site Isolation
The system SHALL keep the records of each site in a separate database file under a data directory that only the service account can read (mode 0700, files 0600). The file of a site SHALL be chosen only from the validated internal site identifier, never from user-supplied text, and a path that escapes the data directory SHALL be refused. A bug or a query in one site's context SHALL NOT be able to read another site's file.

#### Scenario: Files are private
- **WHEN** the data directory is created
- **THEN** the directory has mode 0700 and each database file mode 0600

#### Scenario: Path traversal is refused
- **WHEN** a site identifier containing path separators or dots is used to open a database
- **THEN** the system refuses to open it

### Requirement: Key Rotation
The system SHALL let an administrator rotate the master key by re-wrapping every site's data key under the new master key without re-encrypting the records, and SHALL let an administrator rotate a single site's data key, which re-encrypts that site's records in bounded batches. Rotation SHALL be resumable after a crash, SHALL keep every record readable at every moment and SHALL be recorded in the audit log.

#### Scenario: Master key rotation
- **WHEN** an administrator rotates the master key
- **THEN** every site's data key is wrapped under the new key and all records remain readable

#### Scenario: Interrupted site key rotation
- **WHEN** the process stops in the middle of re-encrypting a site
- **THEN** all records remain readable and a later run finishes the rotation

### Requirement: Retention, Erasure and Crypto-Shredding
The system SHALL delete each record when its form's retention period has passed, by an automated job, and SHALL delete a record immediately when the owner or an administrator deletes it. When a site is deleted, or on the owner's request to erase the CRM, the system SHALL delete the site's database and its wrapped data key, so remaining copies (for example in backups) can no longer be decrypted. Erasure SHALL be recorded in the audit log.

#### Scenario: Retention expires
- **WHEN** a record is older than the retention period of its form
- **THEN** the automated job deletes it and records the deletion

#### Scenario: Site deleted
- **WHEN** a site is deleted
- **THEN** its CRM database and wrapped data key are removed

#### Scenario: Backups become unreadable
- **WHEN** the wrapped data key of a site has been erased
- **THEN** a backup copy of its database cannot be decrypted
