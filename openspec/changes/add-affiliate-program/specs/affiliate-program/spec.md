## Purpose

Lets approved partners refer customers and earn recurring commission on the invoices those customers pay.

## ADDED Requirements

### Requirement: Approved affiliates
The system SHALL let a user apply as an affiliate, SHALL require administrator approval before any link or commission is active, and SHALL record every decision in the audit log.

#### Scenario: Application approved
- **WHEN** an administrator approves an application
- **THEN** the user receives an affiliate link and can see the affiliate screen

#### Scenario: Not approved
- **WHEN** an applicant has not been approved
- **THEN** no link works and no commission accrues

### Requirement: Attribution
The system SHALL attribute a new account to the affiliate whose link was used at sign-up, keep only the first attribution, and refuse self-attribution.

#### Scenario: Sign-up through affiliate link
- **WHEN** a visitor registers through an approved affiliate's link
- **THEN** the account is attributed to that affiliate

### Requirement: Recurring commission
The system SHALL record a commission for each paid invoice of an attributed account for the configured number of months, exactly once per invoice, and SHALL record a reversal when the payment is refunded.

#### Scenario: Invoice paid
- **WHEN** an attributed account's invoice is paid within the commission period
- **THEN** one commission entry is recorded and repeating the event adds none

#### Scenario: Refund
- **WHEN** a paid invoice is refunded
- **THEN** a negative entry offsets its commission

### Requirement: Statements and closing
The system SHALL show affiliates their referrals, conversions and monthly statement, and SHALL let administrators close a month and mark it paid with a payment reference.

#### Scenario: Month closed
- **WHEN** the administrator closes a month and records payment
- **THEN** the statement shows the month as paid with its reference and amount
