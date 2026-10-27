## MODIFIED Requirements

### Requirement: Create Site Flow
The system SHALL provide a "Create site" flow allowing template selection. Before creating the site, the system SHALL verify the account's plan entitlement and SHALL reject the creation with a clear limit error when the account has reached its allowed number of sites or lacks the required feature.

#### Scenario: Create site
- **WHEN** user clicks "Create site" and selects a template
- **THEN** the system creates a site from that template and opens rendered view with AI agent ready for customization

#### Scenario: Site limit reached
- **WHEN** the account has reached the site limit of its plan and attempts to create another site
- **THEN** the system rejects the creation with a clear entitlement error and does not create the site
