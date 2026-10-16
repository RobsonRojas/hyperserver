# custom-domain Specification

## Purpose
Provides users with a panel to bind custom domains and subdomains to their landing pages, including intuitive DNS setup instructions.
## Requirements
### Requirement: User can configure a custom domain
The system SHALL allow a user to specify a custom domain or subdomain to be associated with a specific landing page via a user panel.

#### Scenario: User adds a root domain
- **WHEN** user enters a valid root domain (e.g., `example.com`) in the custom domain panel
- **THEN** the system saves the mapping between the domain and the user's landing page

#### Scenario: User adds a subdomain
- **WHEN** user enters a valid subdomain (e.g., `promo.example.com`) in the custom domain panel
- **THEN** the system saves the mapping between the subdomain and the user's landing page

### Requirement: DNS configuration instructions
The system SHALL present clear and intuitive DNS configuration instructions to the user after a custom domain is configured.

#### Scenario: DNS instructions for root domain
- **WHEN** a user configures a root domain
- **THEN** the system displays instructions to create an A record pointing to the Edge Host IP address

#### Scenario: DNS instructions for subdomain
- **WHEN** a user configures a subdomain
- **THEN** the system displays instructions to create a CNAME record pointing to the main platform domain or an A record pointing to the Edge Host IP address

