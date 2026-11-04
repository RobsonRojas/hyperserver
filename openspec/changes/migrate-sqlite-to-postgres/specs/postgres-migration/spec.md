## Purpose

Define como os dados existentes saem do SQLite e entram no Postgres (e voltam, se preciso) sem perda, sem duplicação e com prova de integridade, para que a virada de banco seja uma operação verificável e reversível.

## ADDED Requirements

### Requirement: Lossless Copy
The migration SHALL copy every table and every row of the platform database, and of every CRM site database, to Postgres preserving values exactly, including text with tabs, line breaks, backslashes and non-ASCII characters, NULLs, floating-point numbers, binary blobs and identity counters.

#### Scenario: Round trip
- **WHEN** a populated database is copied to Postgres and then rebuilt as a new SQLite file
- **THEN** every table of the rebuilt file has the same rows as the original and the same schema definition

#### Scenario: Counters continue
- **WHEN** a row is inserted after the copy
- **THEN** its generated identifier is greater than every copied identifier of that table

### Requirement: Consistent Snapshot
The migration SHALL read the source as of a single instant, so a copy taken while the platform is still writing is internally consistent.

#### Scenario: Writes during the copy
- **WHEN** the source receives writes while it is being copied
- **THEN** the copy contains either all or none of each committed transaction and no partial row

### Requirement: Applied Exactly Once
The copy SHALL run in one transaction under a global lock and record that it was applied. Running it again, or from several places at once, SHALL change nothing and SHALL report that it was already applied.

#### Scenario: Second run is a no-op
- **WHEN** the copy is started on a database that already holds the copied data
- **THEN** it reports "already applied" and modifies no row

#### Scenario: Failure leaves nothing behind
- **WHEN** the copy fails part-way through
- **THEN** the target has no tables and no marker from that run

### Requirement: Verification Gate
The migration SHALL include a verification that compares every table of the source with the target (row count and content digest), prints each divergence, exits with a failure status when any table differs, and exposes the result as a per-table divergence counter. The cutover SHALL NOT proceed while any divergence exists.

#### Scenario: Identical data
- **WHEN** verification runs after a successful copy
- **THEN** it reports every table as identical and exits successfully

#### Scenario: A changed row is detected
- **WHEN** one value differs in the target
- **THEN** verification names the table, reports a non-zero divergence for it and exits with failure

### Requirement: Reversible Cutover
The system SHALL support returning to SQLite after the cutover by rebuilding a new SQLite file from Postgres, without overwriting an existing file, and the platform SHALL run on that file with the same data. The procedure SHALL freeze writes for the shortest possible time, and the source SHALL be preserved untouched until the operator confirms stable operation.

#### Scenario: Rollback after cutover
- **WHEN** the operator rolls back after the platform has written to Postgres
- **THEN** a new SQLite file containing the data written on Postgres is produced and the platform serves from it

#### Scenario: Rollback never overwrites
- **WHEN** the rollback target file already exists
- **THEN** the command refuses and changes nothing

#### Scenario: Source untouched
- **WHEN** the copy and verification run
- **THEN** the source SQLite files are not modified

### Requirement: Rehearsal Before Production
The migration SHALL be rehearsed end to end on a copy of production data in an environment equal to production before the real cutover, and the rehearsal result SHALL be recorded.

#### Scenario: Rehearsal evidence
- **WHEN** a rehearsal completes
- **THEN** the record states the data volume, the copy and verification times, the verification result and the measured write-freeze duration
