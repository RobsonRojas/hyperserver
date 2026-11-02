# report-unsubscribe-confirmation Specification

## Purpose
Torna o cancelamento do relatório intencional e reversível.
## Requirements
### Requirement: Unsubscribe requires a deliberate action
The system SHALL NOT change a site's report preference when the unsubscribe link is merely opened, and SHALL change it only when the owner confirms with a form submission.

#### Scenario: Link scanned
- **WHEN** an automated client opens the unsubscribe link
- **THEN** a confirmation page is shown and the preference is unchanged

#### Scenario: Owner confirms
- **WHEN** the owner submits the confirmation
- **THEN** reports stop and the page offers to resume

### Requirement: One-click header
The system SHALL include list-unsubscribe headers in report e-mails so mail clients can offer one-click unsubscribe, honouring only signed requests.

#### Scenario: Mail client
- **WHEN** a mail client posts the one-click request with the signed token
- **THEN** reports stop for that site

#### Scenario: Bad token
- **WHEN** the token is invalid
- **THEN** nothing changes

