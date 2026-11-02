## Purpose

Transforma a CSP de relatório em proteção aplicada, com evidência de que não quebra os sites.

## ADDED Requirements

### Requirement: Violation reports are collected
The system SHALL accept content-security-policy violation reports on a dedicated endpoint, rate limited, storing only aggregate counts per directive and blocked origin.

#### Scenario: Report received
- **WHEN** a browser posts a violation report
- **THEN** the count for that directive and origin increases and no visitor identifier is stored

### Requirement: Policy is enforced after a clean observation window
The system SHALL enforce the policy once no new violations appear for a configured window, and SHALL allow reverting to report-only by configuration.

#### Scenario: Clean window
- **WHEN** no new violations were reported for seven days
- **THEN** enforcement may be enabled without breaking generated sites

#### Scenario: Rollback
- **WHEN** enforcement causes a problem
- **THEN** setting the variable returns the policy to report-only

### Requirement: Generated sites avoid inline code
The system SHALL generate site pages whose scripts and styles are loaded from files or covered by a nonce or hash, so the site policy does not need to allow all inline code.

#### Scenario: Policy without unsafe-inline
- **WHEN** a generated page is served under the stricter policy
- **THEN** it renders and works with no violation
