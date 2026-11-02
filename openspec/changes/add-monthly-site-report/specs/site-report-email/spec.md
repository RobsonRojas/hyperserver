## Purpose

Sends site owners a monthly e-mail summarizing visits and contacts so they see the value of their site.

## ADDED Requirements

### Requirement: Monthly report
The system SHALL send each site owner, once per calendar month, an e-mail with the site's visits, most viewed pages and contact requests received in the previous month, compared with the month before.

#### Scenario: Report sent
- **WHEN** the monthly job runs for a published site with activity
- **THEN** the owner receives one report with those figures

#### Scenario: Job runs twice
- **WHEN** the job is executed again for the same month
- **THEN** no second report is sent for that site

### Requirement: Opt-out
The system SHALL let the owner stop reports for a site, from the editor and through a one-click link in every report, without logging in.

#### Scenario: Unsubscribe link
- **WHEN** the owner follows the link in a report
- **THEN** reports for that site stop and a confirmation page is shown

### Requirement: No empty noise
The system SHALL send a site with no visits and no contacts only a short report at most once every three months.

#### Scenario: Inactive site
- **WHEN** a site had no activity in the month
- **THEN** a full report is not sent and a short one is sent only if none was sent in the last three months

### Requirement: Delivery reliability
The system SHALL queue reports and retry failed deliveries without sending duplicates.

#### Scenario: Mail provider fails
- **WHEN** a delivery fails
- **THEN** it is retried and at most one e-mail reaches the owner
