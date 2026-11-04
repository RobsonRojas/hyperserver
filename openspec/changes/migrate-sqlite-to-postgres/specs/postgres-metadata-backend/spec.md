## Purpose

Faz a plataforma funcionar sobre Postgres com o mesmo comportamento observável que tinha sobre SQLite, de modo que trocar o banco não mude nenhuma resposta, regra de negócio ou garantia de integridade.

## ADDED Requirements

### Requirement: Backend Selection
The system SHALL select the platform database from configuration: `sqlite` (default for development) or `postgres`. An unknown value, or a Postgres database that does not answer at start, SHALL stop the start with an error that names the setting, and SHALL NOT fall back to another database silently.

#### Scenario: Postgres is selected
- **WHEN** the platform starts with the Postgres backend and a reachable database
- **THEN** every read and write of platform data goes to Postgres and no platform data is written to a local SQLite file

#### Scenario: Unknown backend is refused
- **WHEN** the platform starts with a backend value that is neither `sqlite` nor `postgres`
- **THEN** it exits with a non-zero status and an error naming the setting

#### Scenario: Unreachable Postgres is refused
- **WHEN** the platform starts with the Postgres backend and the database does not answer
- **THEN** it exits with a non-zero status and does not serve requests

### Requirement: Behavioral Equivalence
The system SHALL return the same status codes, response bodies and side effects for the same requests on SQLite and on Postgres, for every route of the platform API, the admin API, public pages, billing, growth, abuse handling, lead capture and CRM.

#### Scenario: The same suite passes on both backends
- **WHEN** the complete automated suite runs once against SQLite and once against Postgres
- **THEN** every test that does not depend on the storage engine passes on both, and each test skipped on one engine is listed with its reason

#### Scenario: Case-insensitive search is preserved
- **WHEN** an administrator searches accounts by part of a username or email in any letter case
- **THEN** the same accounts are returned on both backends

### Requirement: Serialised Writes
The system SHALL keep multi-statement write sequences (read, decide, write) serialised across all processes and nodes that share the database, so that audit hash chains, job claims, leases and rate buckets stay correct under concurrency.

#### Scenario: Audit chain stays intact under concurrent writers
- **WHEN** several processes append audit entries at the same time
- **THEN** the chain verifies with no broken link and no duplicated position

#### Scenario: A job is claimed once
- **WHEN** several runners try to claim the same queued job
- **THEN** exactly one of them runs it

### Requirement: A Failed Statement Does Not Poison The Transaction
A statement that fails inside a transaction (for example a uniqueness violation that the code handles) SHALL NOT prevent the remaining statements of that transaction from running, as on the embedded database.

#### Scenario: Duplicate insert inside a transaction
- **WHEN** a handled duplicate-key failure happens in the middle of a write transaction
- **THEN** the transaction continues and commits its other statements

### Requirement: Connection Loss Is Survivable
The system SHALL answer a request that needs the database while it is unavailable with a controlled error (no crash, no partial write), and SHALL resume serving without a restart when the database returns.

#### Scenario: Database restarts while serving
- **WHEN** Postgres is restarted while the platform is running
- **THEN** requests during the outage receive a controlled error and requests after recovery succeed without restarting the platform

#### Scenario: Connection lost mid-transaction
- **WHEN** the connection drops between the statements of a write transaction
- **THEN** none of that transaction's changes persist

### Requirement: Schema Is Created Once Per Cluster
The system SHALL create or upgrade the Postgres schema through a single idempotent step run under a global lock, and the platform SHALL refuse to start when a migration is pending instead of applying it implicitly from several nodes.

#### Scenario: Concurrent initialisation
- **WHEN** the schema step runs from two places at the same time on an empty database
- **THEN** the schema is created exactly once and both runs finish without error

#### Scenario: Pending migration
- **WHEN** the platform starts on Postgres and a migration file has not been applied
- **THEN** it exits with an error that names the pending migration

### Requirement: CRM Data Lives In The Platform Database
The system SHALL store CRM records, form definitions, audit and per-site keys in the platform database when Postgres is selected, isolated by site, with each record sealed with the site's key exactly as before. Deleting a site SHALL delete all of its CRM records and its keys and SHALL keep the audit trail.

#### Scenario: Submission is stored sealed
- **WHEN** a visitor submits a CRM form on Postgres
- **THEN** the stored record contains no plaintext field value and can be read back only through the site's key

#### Scenario: Site isolation
- **WHEN** a request for one site asks for records
- **THEN** it never returns a record of another site

#### Scenario: Erasure
- **WHEN** a site is deleted
- **THEN** its CRM records and keys no longer exist and the audit entries remain
