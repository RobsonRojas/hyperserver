# lead-capture Specification

## Purpose
Captures visitors as actionable leads: per-site forms, a validated submission endpoint with spam protection, lead storage with consent, owner notification and export, all without exposing personal data in logs.
## Requirements
### Requirement: Per-Site Lead Form
The system SHALL let a site owner enable and configure a lead form per site, choosing which fields are collected (at minimum name, e-mail, phone and message, plus optional custom fields), the consent text and the destination for notifications. The generated site SHALL render an accessible form with labels and field-level error messages, and SHALL NOT render a form when the feature is disabled.

#### Scenario: Form renders when enabled
- **WHEN** a site has the lead form enabled
- **THEN** the generated site includes the configured form with labels and a consent control

#### Scenario: Form is absent when disabled
- **WHEN** a site does not have the lead form enabled
- **THEN** no submission endpoint is advertised and no form is rendered

#### Scenario: Owner configures required fields
- **WHEN** the owner marks fields as required
- **THEN** the form and the server both enforce those requirements

### Requirement: Lead Submission Endpoint
The system SHALL expose a per-site submission endpoint that accepts form data, validates every field on the server, enforces a body-size and content-type limit, sanitizes input and returns a success response without echoing personal data. Submissions for an unknown or suspended site SHALL be rejected without revealing whether the site exists.

#### Scenario: Valid submission is accepted
- **WHEN** a visitor submits a valid form for an active site
- **THEN** the system stores the lead and responds with a non-identifying success message

#### Scenario: Invalid submission is rejected per field
- **WHEN** a required field is missing or malformed
- **THEN** the response reports the field errors and no lead is stored

#### Scenario: Oversized submission is rejected
- **WHEN** a submission exceeds the configured size limit
- **THEN** the system rejects it with `413 Payload Too Large` and stores nothing

#### Scenario: Suspended site cannot receive leads
- **WHEN** a submission targets a suspended site
- **THEN** the system rejects it without disclosing whether the site exists

### Requirement: Spam and Abuse Protection
The system SHALL protect the submission endpoint against automated abuse using at least a honeypot field, a minimum completion time, and per-client and per-site rate limits, and SHALL quarantine or discard submissions scored as spam without notifying the visitor. Protection SHALL NOT block legitimate submissions from assistive technology.

#### Scenario: Honeypot submission is discarded
- **WHEN** a bot fills the hidden field
- **THEN** the submission is not stored as a lead and the response is indistinguishable from success

#### Scenario: Rate limit protects a site
- **WHEN** a client exceeds the allowed submission rate for a site
- **THEN** further submissions are rejected with `429 Too Many Requests`

#### Scenario: Instant automated submission is suspicious
- **WHEN** a submission is completed faster than a human plausibly could
- **THEN** it is quarantined or discarded according to policy

#### Scenario: Assistive technology is not penalized
- **WHEN** a visitor using assistive technology submits a valid form at a human pace
- **THEN** the lead is accepted normally

### Requirement: Lead Storage, Consent and Retention
The system SHALL store each lead associated with its site, including the consent text/version accepted, the source page, the timestamp and the submission status. The owner SHALL be able to list, filter and export leads as CSV, and to delete a lead on request. Personal data SHALL be retained only for the configured period and then deleted or anonymized by an automated job.

#### Scenario: Consent is recorded with the lead
- **WHEN** a lead is accepted
- **THEN** the stored record includes the consent text/version and the source page

#### Scenario: Owner exports leads
- **WHEN** the owner exports the leads of a site
- **THEN** a CSV containing the site's leads is produced

#### Scenario: Deletion request is honored
- **WHEN** the owner deletes a lead
- **THEN** the lead's personal data is removed and the action is recorded

#### Scenario: Retention expires
- **WHEN** a lead is older than the configured retention period
- **THEN** the automated job deletes or anonymizes it

### Requirement: Owner Notification and Privacy
The system SHALL notify the site owner of a new lead through the transactional e-mail subsystem without blocking acceptance of the lead, and SHALL NOT write personal data to access logs or error logs. A notification failure SHALL NOT lose the lead.

#### Scenario: New lead notifies the owner
- **WHEN** a valid lead is accepted and notifications are configured
- **THEN** an e-mail is sent to the configured destination

#### Scenario: E-mail failure does not lose the lead
- **WHEN** the notification cannot be delivered
- **THEN** the lead remains stored and the failure is recorded without personal data

#### Scenario: Logs contain no personal data
- **WHEN** a submission is processed
- **THEN** no access log or error log record contains the submitted personal data

