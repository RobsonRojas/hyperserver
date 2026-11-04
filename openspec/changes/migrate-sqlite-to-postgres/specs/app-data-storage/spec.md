## MODIFIED Requirements

### Requirement: Data Storage
The system SHALL persist user and application data in a relational database. In production the database SHALL be Postgres and SHALL be shared by every node; in development and in unit tests it MAY be the embedded SQLite database. Both SHALL expose the same application behavior and SHALL use the same versioned migrations.

#### Scenario: Save application data
- **WHEN** an application's details are updated
- **THEN** the changes are persisted to the configured database

#### Scenario: Production uses Postgres
- **WHEN** the platform runs in production
- **THEN** all platform data, including CRM data, is persisted in Postgres and no production data is written to a local database file

#### Scenario: Development uses the embedded database
- **WHEN** the platform runs in development without a Postgres configuration
- **THEN** data is persisted in the embedded SQLite database with the same behavior

### Requirement: Database Migrations
The system SHALL provide a mechanism to execute database migrations to evolve the schema in a controlled manner, on both SQLite and Postgres. Each migration SHALL run inside a transaction and SHALL be recorded as applied only after it commits successfully. Re-running the migrations when they are already applied SHALL be a no-op. If a migration fails, the system SHALL roll back its changes, SHALL NOT record it as applied, and SHALL report the offending migration. On Postgres a migration SHALL be applied once for the whole cluster, under a global lock.

#### Scenario: Run migrations
- **WHEN** a new migration is applied
- **THEN** the database schema is updated without losing existing compatible data

#### Scenario: Re-running is a no-op
- **WHEN** the system starts with all migrations already applied
- **THEN** no migration is re-executed and the schema is unchanged

#### Scenario: Additive column already present is tolerated
- **WHEN** a migration adds a column that already exists
- **THEN** the system skips that statement without failing the migration

#### Scenario: Failed migration leaves no partial state
- **WHEN** a migration fails part-way through
- **THEN** its changes are rolled back, the migration is not recorded as applied, and the error names the migration

#### Scenario: Seeds are idempotent
- **WHEN** seeds are run more than once
- **THEN** existing seed rows are not duplicated

#### Scenario: Cluster applies a migration once
- **WHEN** two nodes try to apply the same migration on Postgres
- **THEN** it is applied once and recorded once
