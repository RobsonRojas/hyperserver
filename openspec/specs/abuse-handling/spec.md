# abuse-handling Specification

## Purpose
Provides a defensible process to receive, triage and act on reports of abusive content hosted on the platform, protecting the platform's domains and third parties while preserving due process for site owners.
## Requirements
### Requirement: Public Abuse Reporting
The system SHALL provide a public channel to report abusive content hosted on the platform, reachable without an account, accepting at least the reported URL or domain, a category (for example phishing, malware, illegal content, trademark violation or spam), a description and optional evidence and reporter contact. The channel SHALL be rate limited, SHALL return a case identifier, and SHALL NOT require the reporter to reveal their identity.

#### Scenario: Report is accepted and tracked
- **WHEN** a reporter submits a complete abuse report
- **THEN** the system creates a case with a unique identifier and confirms receipt

#### Scenario: Incomplete report is rejected
- **WHEN** a report omits the target or a valid category
- **THEN** the system rejects it with actionable field errors

#### Scenario: Reporter identity is optional
- **WHEN** a reporter submits without providing contact information
- **THEN** the report is accepted and can still be processed

#### Scenario: Reporting is rate limited
- **WHEN** a client submits reports above the allowed rate
- **THEN** further submissions are throttled

### Requirement: Triage Workflow With Deadlines
The system SHALL queue reports for administrative triage with a state (`new`, `triaged`, `actioned`, `dismissed`), an assigned reviewer, notes and timestamps, and SHALL track acknowledgment and decision deadlines. Reports of illegal content or active phishing SHALL be prioritized.

#### Scenario: Case enters triage
- **WHEN** an administrator opens a new case and records an assessment
- **THEN** the case moves to `triaged` with the reviewer and timestamp recorded

#### Scenario: Priority cases are surfaced first
- **WHEN** a case is categorized as illegal content or phishing
- **THEN** it is prioritized in the queue over lower-severity categories

#### Scenario: Deadline breach is visible
- **WHEN** a case passes its acknowledgment or decision deadline
- **THEN** the queue shows it as overdue for follow-up

### Requirement: Enforcement Actions
The system SHALL allow an administrator to warn the owner, suspend a site or domain, remove specific content, or dismiss the case, recording the action, reason, actor and timestamp. For clear illegal content or active phishing the system MAY suspend immediately; otherwise it SHALL notify the owner and allow a response window before suspension.

#### Scenario: Site is suspended with a reason
- **WHEN** an administrator suspends a site or domain
- **THEN** the site stops being served and the action is recorded with reason, actor and time

#### Scenario: Non-urgent case allows a response
- **WHEN** a case is not an emergency and the owner is notified
- **THEN** the owner has a response window before enforcement

#### Scenario: Case is dismissed
- **WHEN** an administrator determines the report is unfounded
- **THEN** the case is dismissed with a recorded justification and no change to the site

#### Scenario: Action is auditable
- **WHEN** enforcement history is reviewed
- **THEN** every action on the case is attributable and immutable

### Requirement: Owner Notification and Appeal
The system SHALL notify the site owner of an enforcement action with the reason and the available appeal channel, and SHALL allow the owner to appeal. An appeal SHALL be reviewed by an administrator other than the one who applied the action, and the outcome SHALL be recorded.

#### Scenario: Owner is notified of suspension
- **WHEN** a site is suspended
- **THEN** the owner receives a notification stating the reason and how to appeal

#### Scenario: Appeal is reviewed independently
- **WHEN** the owner appeals the action
- **THEN** a different administrator reviews it and records the decision

#### Scenario: Successful appeal restores the site
- **WHEN** an appeal is upheld
- **THEN** the site is restored to service and the restoration is recorded

### Requirement: Suspended Content Serving Behavior
A suspended site or domain SHALL NOT serve the site's content. The system SHALL return a neutral response that does not expose the site, its owner or any internal reason, and SHALL continue to answer health and platform functions normally.

#### Scenario: Suspended site serves no content
- **WHEN** a visitor requests a suspended site or its custom domain
- **THEN** the system returns a neutral response without the site's content

#### Scenario: Suspension does not leak details
- **WHEN** the neutral response is inspected
- **THEN** it does not reveal the owner, the report or the internal reason

#### Scenario: Other sites are unaffected
- **WHEN** one site is suspended
- **THEN** other sites and platform endpoints continue to operate normally

### Requirement: Evidence Retention and Confidentiality
The system SHALL retain case evidence and communications for the configured period, SHALL restrict access to authorized administrators, and SHALL NOT disclose the reporter's identity to the reported party without a legal obligation or explicit consent.

#### Scenario: Reporter identity is protected
- **WHEN** the site owner views the enforcement notice
- **THEN** the reporter's identity is not disclosed

#### Scenario: Evidence expires
- **WHEN** the retention period for a closed case elapses
- **THEN** the evidence is deleted or anonymized according to policy

