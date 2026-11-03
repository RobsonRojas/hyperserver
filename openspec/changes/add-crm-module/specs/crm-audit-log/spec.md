## ADDED Requirements

### Requirement: Every CRM Action Is Logged
The system SHALL append an audit entry for every action on CRM data or configuration: record created by a visitor submission, record viewed, records listed, record edited, record deleted (single, bulk, retention, site erasure), export, form created, changed, published or removed, CRM enabled or disabled, key rotation, and every access attempt that was denied. Each entry SHALL carry the time, the actor (user id, `visitor` or `system`), the role, the action, the site, the target identifier, the outcome and a keyed hash of the client address, and SHALL NOT carry any submitted value, note, e-mail, phone or name.

#### Scenario: Submission is logged
- **WHEN** a visitor submission is accepted
- **THEN** an entry with the action, site, form, record id and outcome exists and contains no submitted value

#### Scenario: Read is logged
- **WHEN** a user opens a record
- **THEN** an entry records who read which record

#### Scenario: Denied access is logged
- **WHEN** a user requests a record of a site they do not own
- **THEN** the denial is recorded with the actor and the target and the response stays `404`

#### Scenario: Export is logged with its scope
- **WHEN** a user exports records
- **THEN** the entry holds the filter used and the number of rows

### Requirement: Tamper-Evident Chain
The audit entries SHALL be chained: each one stores the hash of the previous entry, and the application SHALL provide no operation that updates or deletes an entry. A verification operation SHALL walk the chain and report the first broken link. The entry of a data change SHALL be written before the change, so a change is never committed without its entry, and a change that then fails SHALL add an entry with the failed outcome.

#### Scenario: Chain verifies
- **WHEN** the chain is verified after normal use
- **THEN** the verification reports no break

#### Scenario: Altered entry is detected
- **WHEN** a stored entry is modified directly in the database
- **THEN** the verification reports the first entry whose link is broken

#### Scenario: No change without an entry
- **WHEN** the entry cannot be written
- **THEN** the data change is not performed

### Requirement: Audit Consultation
The system SHALL let an administrator query the whole CRM audit log filtered by actor, site, action, outcome and period, and SHALL let an owner query only the entries of their own sites. Consultation SHALL be paginated and SHALL itself be recorded. The system SHALL provide the administrator with a verification of the chain and an export of the log.

#### Scenario: Owner sees only own entries
- **WHEN** an owner queries the log
- **THEN** only entries of the sites that owner owns are returned

#### Scenario: Administrator filters the log
- **WHEN** an administrator filters the log by action and period
- **THEN** all matching entries of all sites are returned

#### Scenario: Consultation is recorded
- **WHEN** anyone reads the log
- **THEN** an entry records the consultation

### Requirement: Log Retention
The audit entries SHALL never be removed by the application, because removing one breaks the chain. They SHALL survive the deletion of the site or of the record they refer to; archiving entries older than twelve months is an operator decision made outside the application. Only identifiers, never personal values, SHALL remain in them, so keeping them does not retain personal data.

#### Scenario: Entries outlive records
- **WHEN** a record is deleted
- **THEN** the entries about it remain and contain no personal value

#### Scenario: Entries survive site deletion
- **WHEN** a site is deleted
- **THEN** the audit entries of its CRM are kept for the retention period
