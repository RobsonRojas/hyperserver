## Purpose

Estabelece as provas exigidas antes de declarar a migração para Postgres concluída: que os dados estão íntegros, que o sistema se comporta igual nos dois bancos e que ele resiste a concorrência e a falhas.

## ADDED Requirements

### Requirement: Suite Parity
The project SHALL run its complete automated suite against SQLite and against Postgres, in a repeatable way with an isolated schema per test process, and SHALL treat a failure on either engine as a release blocker.

#### Scenario: Both engines green
- **WHEN** the release gate runs
- **THEN** the suite result for SQLite and for Postgres are both reported and both must pass

#### Scenario: Isolation between tests
- **WHEN** two test processes run against the same Postgres server
- **THEN** neither can see or alter the other's data

### Requirement: Data Fidelity Tests
The project SHALL test the copy with data chosen to break naive converters: values containing tab, newline, carriage return, backslash, quotes, `\N`, emoji and accented text; empty strings versus NULL; very long text; integers beyond 32 bits; floating-point values; binary blobs with zero bytes; and tables with composite keys.

#### Scenario: Adversarial values survive
- **WHEN** such values are copied and read back
- **THEN** each value is byte-identical and NULL stays NULL

#### Scenario: Realistic volume
- **WHEN** a database with at least 100 000 rows in its largest tables is copied
- **THEN** the copy and verification complete, the result is identical, and the elapsed time is recorded

### Requirement: Concurrency Tests
The project SHALL test, against Postgres with several processes, that leases and fencing tokens, the shared rate limit, the generation job queue, audit hash chains and transaction serialisation behave correctly under contention, including two platform nodes sharing one database.

#### Scenario: Two nodes share a rate limit
- **WHEN** clients alternate requests between two platform nodes on one Postgres
- **THEN** the combined number of accepted requests respects the configured limit

#### Scenario: Concurrent publishers are serialised
- **WHEN** two nodes try to publish the same site at once
- **THEN** one waits or is refused and the stale holder cannot publish after its lease passes

#### Scenario: Chains stay valid under load
- **WHEN** many concurrent requests append to the admin and CRM audit chains
- **THEN** both chains verify end to end afterwards

### Requirement: Failure Injection Tests
The project SHALL test the behaviour of the platform when Postgres is stopped, restarted, slow, or when the connection drops mid-transaction, and when the migration or the deploy is interrupted at each step.

#### Scenario: Database outage
- **WHEN** Postgres is stopped for several seconds during traffic and started again
- **THEN** requests during the outage fail in a controlled way, no data is half-written, and service resumes without restarting the platform

#### Scenario: Interrupted copy
- **WHEN** the copy process is killed at an arbitrary moment
- **THEN** the target holds no partial schema and a new run succeeds

#### Scenario: Interrupted deploy
- **WHEN** the deploy is interrupted after the schema step and before the traffic switch
- **THEN** the previous version keeps serving and re-running the deploy completes it

### Requirement: Clean Deploy Rehearsal
The project SHALL provide an automated rehearsal that builds the images, starts the whole stack from empty volumes, creates the schema, creates the first administrator, exercises the main user journeys (sign up, login, create a site, bind a domain, lead capture, CRM submission, billing webhook, report), restarts every service, verifies that the data survived, and tears everything down.

#### Scenario: From zero to working
- **WHEN** the rehearsal runs on a machine with only the container engine
- **THEN** every journey succeeds and the data is still present after a full restart of the stack

#### Scenario: Idempotent re-run
- **WHEN** the schema step and the deploy are run a second time on the running stack
- **THEN** nothing changes and the stack stays healthy

### Requirement: Evidence Is Recorded
The project SHALL record the results of the verification (suite results per engine, fidelity and volume results, concurrency and failure results, rehearsal timings) in a document kept with the repository, with date and version.

#### Scenario: Report exists
- **WHEN** the change is considered complete
- **THEN** the repository contains the report with every result above and the commit it refers to
