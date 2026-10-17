# custom-domain Specification

## Purpose
Provides users with a panel to bind custom domains and subdomains to their landing pages, including intuitive DNS setup instructions.
## Requirements
### Requirement: User can configure a custom domain
The system SHALL allow a user to specify a custom domain or subdomain to be associated with a specific landing page they own, via a user panel. A domain SHALL be bound to at most one site across the whole platform, and a user SHALL only be able to bind, view or remove domains for sites they own. The system SHALL reject malformed domains.

#### Scenario: User adds a root domain
- **WHEN** user enters a valid root domain (e.g., `example.com`) in the custom domain panel
- **THEN** the system saves the mapping between the domain and the user's landing page

#### Scenario: User adds a subdomain
- **WHEN** user enters a valid subdomain (e.g., `promo.example.com`) in the custom domain panel
- **THEN** the system saves the mapping between the subdomain and the user's landing page

#### Scenario: Domain already bound elsewhere
- **WHEN** a user tries to bind a domain that is already bound to another site
- **THEN** the system rejects the request with `409 Conflict` and does not change any mapping

#### Scenario: User binds a domain to a site they do not own
- **WHEN** a user tries to bind a domain to another user's site
- **THEN** the system rejects the request with `403 Forbidden`

#### Scenario: Malformed domain is rejected
- **WHEN** a user submits a domain that is not a valid DNS name
- **THEN** the system rejects the request with `400 Bad Request`

#### Scenario: User removes a domain
- **WHEN** a user removes a domain they own
- **THEN** the mapping is deleted and the domain is available to bind again

### Requirement: DNS configuration instructions
The system SHALL present clear and intuitive DNS configuration instructions to the user after a custom domain is configured, including the exact records to create and the platform's target address.

#### Scenario: DNS instructions for root domain
- **WHEN** a user configures a root domain
- **THEN** the system displays instructions to create an A record pointing to the Edge Host IP address

#### Scenario: DNS instructions for subdomain
- **WHEN** a user configures a subdomain
- **THEN** the system displays instructions to create a CNAME record pointing to the main platform domain or an A record pointing to the Edge Host IP address

#### Scenario: Instructions reflect the configured domain
- **WHEN** a user views DNS instructions for a configured domain
- **THEN** the instructions name that exact domain and the platform's configured target address

