## MODIFIED Requirements

### Requirement: Scheduled Consistent Backups
The system SHALL create backups of the production database (Postgres) using a consistent mechanism (a transactionally consistent dump, not a raw copy of the data files) at a configurable interval, storing them under a configurable directory or object storage with a timestamped, unique name per run. Where the embedded SQLite database is used, the online backup mechanism SHALL be used.

#### Scenario: Periodic backup runs unattended
- **WHEN** the backup schedule elapses while the edge host is serving requests
- **THEN** a consistent backup is produced without stopping the service

#### Scenario: Backup names are unique and ordered
- **WHEN** several scheduled backups have completed
- **THEN** each backup has a distinct timestamped name allowing chronological ordering

### Requirement: Retention Policy
The system SHALL retain the most recent configurable number of daily backups and SHALL delete older backups automatically, keeping at least the newest one at all times.

#### Scenario: Old backups are pruned
- **WHEN** the number of stored backups exceeds the configured retention count
- **THEN** the oldest backups beyond the retention count are deleted and the newest backup remains

### Requirement: Backup Verification
The system SHALL periodically verify backups by restoring the newest backup into a temporary database and comparing it with the source (row counts per table) or running the engine's integrity check, and SHALL make the verification result observable (log and/or metric).

#### Scenario: Valid backup passes verification
- **WHEN** verification runs against a healthy backup
- **THEN** the restore into a temporary database succeeds, the comparison passes, and a success result is recorded

#### Scenario: Corrupted backup is detected
- **WHEN** verification runs against a corrupted backup
- **THEN** the verification fails loudly (non-zero result and an error record), so monitoring can alert

### Requirement: Failure Is Observable and Non-Disruptive
A failed backup or verification SHALL NOT interrupt service operation and SHALL produce an observable error signal (log record and/or failing metric) so the operator is alerted.

#### Scenario: Backup failure does not take the service down
- **WHEN** a backup run fails (e.g. disk full)
- **THEN** the edge host keeps serving requests and an error record with the failure reason is emitted

### Requirement: Point-In-Time Recovery Objective
The system SHALL document and test a recovery procedure for the production database that restores service from the latest verified backup, and SHALL state the maximum data loss (recovery point) and the time to restore (recovery time) that the procedure achieves.

#### Scenario: Restore drill
- **WHEN** the restore drill is executed from the latest backup into a clean database
- **THEN** the platform starts on it, the data matches the backup, and the measured recovery time is recorded
