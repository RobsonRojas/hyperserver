## ADDED Requirements

### Requirement: Free platform subdomain
The system SHALL let a user claim one platform subdomain `<subdomain>.<platform base domain>` for a site they own. Because the platform controls that zone, a platform subdomain SHALL be active immediately without DNS ownership verification. The label SHALL be validated and unique per host-surface-routing, and removing it SHALL free the label.

#### Scenario: User claims a subdomain
- **WHEN** a user claims `loja` for a site they own and the label is valid and free
- **THEN** the site is served at `loja.ideiasemacao.com.br` without a TXT verification step

#### Scenario: User claims a subdomain for a site they do not own
- **WHEN** a user claims a subdomain for another user's site
- **THEN** the system rejects the request with `403 Forbidden`

#### Scenario: User releases a subdomain
- **WHEN** a user removes their platform subdomain
- **THEN** requests for it return `404 Not Found` and the label can be claimed again

## MODIFIED Requirements

### Requirement: DNS configuration instructions
The system SHALL present clear and intuitive DNS configuration instructions to the user after a custom domain is configured, including the exact records to create and the platform's target address. For subdomains of the platform base domain, no DNS instructions are required.

#### Scenario: DNS instructions for root domain
- **WHEN** a user configures a root domain
- **THEN** the system displays instructions to create an A record pointing to the Edge Host IP address

#### Scenario: DNS instructions for subdomain of a customer domain
- **WHEN** a user configures a subdomain of their own domain (e.g., `promo.example.com`)
- **THEN** the system displays instructions to create a CNAME record pointing to the platform domain or an A record pointing to the Edge Host IP address

#### Scenario: Instructions reflect the configured domain
- **WHEN** a user views DNS instructions for a configured domain
- **THEN** the instructions name that exact domain and the platform's configured target address

#### Scenario: Instructions include the ownership record
- **WHEN** a user views DNS instructions for a domain pending verification
- **THEN** the instructions include the exact TXT record name and token value required to prove ownership of that domain
