## Purpose

Enables agencies and resellers to manage multiple client sites under their own brand, with delegated administration, consolidated billing and strict tenant isolation.

## ADDED Requirements

### Requirement: Agency Account and Sub-accounts
The system SHALL allow an account to be designated as an agency, which can create and invite sub-accounts and link existing accounts that consent to the relationship. Each sub-account SHALL keep its own owner, sites, domains and data, and SHALL belong to at most one agency at a time.

#### Scenario: Agency creates a sub-account
- **WHEN** an agency administrator creates or invites a sub-account
- **THEN** the sub-account is linked to the agency and its owner can access it

#### Scenario: Sub-account belongs to one agency
- **WHEN** an agency attempts to link an account already linked to another agency
- **THEN** the system rejects the link

#### Scenario: Consent is required to link an existing account
- **WHEN** an agency requests to link an existing account
- **THEN** the link only takes effect after the account owner accepts

### Requirement: Delegated Administration
Agency administrators SHALL be able to view and manage the sites and domains of their sub-accounts within the agency's entitlements, while the sub-account owner retains visibility of those operations. Every delegated action SHALL be attributable to the acting agency user.

#### Scenario: Agency manages a client site
- **WHEN** an agency administrator edits or publishes a sub-account site
- **THEN** the change is applied and recorded as performed by that agency user

#### Scenario: Client retains visibility
- **WHEN** the sub-account owner reviews the site's activity
- **THEN** delegated changes are visible with their author

#### Scenario: Cross-agency access is denied
- **WHEN** an agency user attempts to access a sub-account of another agency
- **THEN** the system denies the operation

### Requirement: White-Label Branding
The system SHALL allow an agency to brand the panel presented to its sub-accounts with a logo, color palette and a custom panel domain, without changing the platform's public site-serving behavior. Branding assets SHALL be validated and served over HTTPS.

#### Scenario: Agency sets its brand
- **WHEN** an agency uploads a logo and sets colors
- **THEN** its sub-accounts see the agency brand in the panel

#### Scenario: Custom panel domain
- **WHEN** an agency configures a custom panel domain that it controls
- **THEN** the panel is served under that domain with a valid certificate

#### Scenario: Invalid brand asset is rejected
- **WHEN** an agency uploads an unsupported or unsafe asset
- **THEN** the system rejects it with a clear error

### Requirement: Consolidated Billing
The agency SHALL be able to pay for its sub-accounts on a single consolidated subscription or invoice, with each sub-account's plan and usage attributed to the agency. The agency SHALL see the aggregate and per-sub-account usage for the cycle.

#### Scenario: Agency pays for sub-accounts
- **WHEN** the agency's consolidated invoice is paid
- **THEN** the covered sub-accounts remain active for the cycle

#### Scenario: Usage is attributable
- **WHEN** the agency reviews the cycle
- **THEN** it sees aggregate usage and a breakdown per sub-account

#### Scenario: Unpaid consolidated invoice affects only covered accounts
- **WHEN** a consolidated invoice becomes overdue beyond the grace period
- **THEN** only the sub-accounts covered by that invoice are suspended

### Requirement: Sub-account Offboarding
The system SHALL allow a sub-account to be unlinked from an agency, either by the agency or by the sub-account owner, preserving the sub-account's data and transferring billing responsibility according to the chosen arrangement. Delegated access SHALL be revoked at unlink time.

#### Scenario: Sub-account leaves the agency
- **WHEN** a sub-account is unlinked
- **THEN** the agency loses delegated access and the sub-account keeps its sites and data

#### Scenario: Billing responsibility is explicit
- **WHEN** a sub-account is unlinked
- **THEN** the system records who is responsible for its billing going forward
