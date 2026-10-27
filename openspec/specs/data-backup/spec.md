# data-backup Specification

## Purpose
Garante que a perda de disco ou corrupção do banco SQLite não resulte em perda permanente de dados de usuários, sites e domínios: backups são automáticos, retidos por política e comprovadamente restauráveis.
## Requirements
### Requirement: Scheduled Consistent Backups
The system SHALL create backups of the SQLite database using a consistent backup mechanism (online backup, not a raw file copy) at a configurable interval, storing them under a configurable directory with a timestamped, unique filename per run.

#### Scenario: Periodic backup runs unattended
- **WHEN** the backup schedule elapses while the edge host is serving requests
- **THEN** a consistent backup file is produced without stopping the service

#### Scenario: Backup filenames are unique and ordered
- **WHEN** several scheduled backups have completed
- **THEN** each backup has a distinct timestamped filename allowing chronological ordering

### Requirement: Retention Policy
The system SHALL retain the most recent configurable number of daily backups and SHALL delete older backups automatically, keeping at least the newest one at all times.

#### Scenario: Old backups are pruned
- **WHEN** the number of stored backups exceeds the configured retention count
- **THEN** the oldest backups beyond the retention count are deleted and the newest backup remains

### Requirement: Backup Verification
The system SHALL periodically verify backups by running SQLite's integrity check against the newest backup and by performing a restore into a temporary location, and SHALL make the verification result observable (log and/or metric).

#### Scenario: Valid backup passes verification
- **WHEN** verification runs against a healthy backup
- **THEN** the integrity check passes, the restore into a temporary location succeeds, and a success result is recorded

#### Scenario: Corrupted backup is detected
- **WHEN** verification runs against a corrupted backup file
- **THEN** the verification fails loudly (non-zero result and an error record), so monitoring can alert

### Requirement: Failure Is Observable and Non-Disruptive
A failed backup or verification SHALL NOT interrupt service operation and SHALL produce an observable error signal (log record and/or failing metric) so the operator is alerted.

#### Scenario: Backup failure does not take the service down
- **WHEN** a backup run fails (e.g. disk full)
- **THEN** the edge host keeps serving requests and an error record with the failure reason is emitted

