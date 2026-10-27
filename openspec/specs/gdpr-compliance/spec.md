# gdpr-compliance Specification

## Purpose
Ensures the platform supports GDPR/LGPD requirements including consent, data access/export/deletion, privacy policy, and auditability.
## Requirements
### Requirement: Consent Management
The system SHALL obtain and record user consent where required.

#### Scenario: Consent capture
- **WHEN** a user registers or accesses data collection points
- **THEN** the system captures consent and stores consent records

### Requirement: Data Export
The system SHALL allow users to export their personal data.

#### Scenario: Request data export
- **WHEN** a user requests data export
- **THEN** the system provides a portable export of their personal data

### Requirement: Data Deletion
The system SHALL allow users to request deletion of their personal data.

#### Scenario: Request deletion
- **WHEN** a user requests account/data deletion
- **THEN** the system processes deletion in accordance with retention rules

### Requirement: Privacy Policy
The system SHALL make a privacy policy available to users.

#### Scenario: View privacy policy
- **WHEN** a user accesses privacy policy
- **THEN** the policy is presented

### Requirement: Data Minimization and Retention
The system SHALL apply data minimization and retention policies.

#### Scenario: Retention enforcement
- **WHEN** retention period expires
- **THEN** the system deletes or anonymizes data per policy

### Requirement: Records of Processing Activities
The system SHALL maintain a versioned record of processing activities describing, for each purpose, the categories of personal data, the data subjects, the legal basis, the retention period and the recipients or subprocessors involved. The record SHALL be available to the operator and SHALL be updated when a new processing purpose is introduced.

#### Scenario: Purpose is documented
- **WHEN** the operator consults the processing record
- **THEN** each active purpose lists its data categories, legal basis, retention and recipients

#### Scenario: New purpose requires documentation
- **WHEN** a feature introduces a new processing purpose
- **THEN** the processing record is updated before the feature is enabled in production

#### Scenario: Records are versioned
- **WHEN** the processing record changes
- **THEN** the previous version remains identifiable for audit

### Requirement: Documented Legal Basis Per Purpose
The system SHALL associate every processing purpose with a documented legal basis and SHALL record consent where consent is the basis, including the consent text version and timestamp. The public privacy policy SHALL reflect the documented purposes and bases.

#### Scenario: Consent records the version
- **WHEN** a user grants consent
- **THEN** the record identifies the consent text version and the time it was granted

#### Scenario: Policy matches processing
- **WHEN** the privacy policy is reviewed
- **THEN** the stated purposes and legal bases match the processing record

### Requirement: Subprocessor Management and Data Processing Agreements
The system SHALL maintain a public list of subprocessors that handle personal data on its behalf, including AI, e-mail, payment and hosting providers, and SHALL require contractual data-processing terms with each. Tenants SHALL be able to review the subprocessor list, and material changes SHALL be communicated before they take effect.

#### Scenario: Subprocessor list is public
- **WHEN** a tenant reviews the privacy information
- **THEN** the current subprocessors and their purposes are listed

#### Scenario: New subprocessor is announced
- **WHEN** a new subprocessor is added
- **THEN** tenants are informed in advance and the list is updated

#### Scenario: No processing without terms
- **WHEN** a provider that handles personal data is integrated
- **THEN** data-processing terms are in place before personal data is sent to it

### Requirement: Incident Response and Notification
The system SHALL record security incidents with severity, affected data and timeline, and SHALL support notifying affected tenants and the competent authority within the legally required deadline. A post-incident review SHALL be recorded.

#### Scenario: Incident is recorded
- **WHEN** a personal-data incident is identified
- **THEN** a record captures severity, scope, timeline and containment actions

#### Scenario: Notification deadline is met
- **WHEN** an incident requires notification
- **THEN** affected tenants and the authority are notified within the applicable deadline

#### Scenario: Post-incident review is documented
- **WHEN** an incident is closed
- **THEN** a review records root cause and preventive actions

### Requirement: Administrative Access Audit
The system SHALL keep an immutable log of administrative access to and changes of personal data, recording actor, action, target, timestamp and origin, and SHALL make the log queryable by the operator for the retention period.

#### Scenario: Administrative change is logged
- **WHEN** an administrator changes personal data
- **THEN** an immutable entry records who changed what, when and from where

#### Scenario: Log is queryable
- **WHEN** the operator investigates an access
- **THEN** the relevant entries can be retrieved for the retention period

