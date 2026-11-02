# custom-domain Specification

## Purpose
Provides users with a panel to bind custom domains and subdomains to their landing pages, including intuitive DNS setup instructions.
## Requirements
### Requirement: User can configure a custom domain
The system SHALL allow a user to specify a custom domain or subdomain to be associated with a specific landing page they own, via a user panel. A domain SHALL be bound to at most one site across the whole platform, and a user SHALL only be able to bind, view or remove domains for sites they own. The system SHALL reject malformed domains. A newly bound domain SHALL be created in a pending state and SHALL NOT be served to visitors until its ownership is verified.

#### Scenario: User adds a root domain
- **WHEN** user enters a valid root domain (e.g., `example.com`) in the custom domain panel
- **THEN** the system saves the mapping in pending verification state and presents the DNS records required to verify ownership

#### Scenario: User adds a subdomain
- **WHEN** user enters a valid subdomain (e.g., `promo.example.com`) in the custom domain panel
- **THEN** the system saves the mapping in pending verification state and presents the DNS records required to verify ownership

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

### Requirement: Domain Ownership Verification
The system SHALL require proof of control over a custom domain before serving it. On binding, the system SHALL generate a unique, unpredictable verification token for that domain and instruct the user to publish it as a DNS TXT record under a dedicated verification name. The system SHALL record the domain as `pending`, `verified` or `failed`, SHALL verify ownership by resolving the TXT record, SHALL allow the owner to request re-verification, and SHALL re-check verified domains periodically. Only a `verified` domain SHALL be routed to its site; a `pending` or `failed` domain SHALL NOT serve the site's content. A verification attempt SHALL fail safely when DNS is unavailable, keeping the previous state.

#### Scenario: Domain becomes active after verification
- **WHEN** the owner publishes the instructed TXT record and requests verification
- **THEN** the system marks the domain as verified and starts serving the site for that domain

#### Scenario: Missing or mismatched TXT record keeps the domain inactive
- **WHEN** verification is requested but the TXT record is absent or contains a different token
- **THEN** the domain remains pending or becomes failed and requests for that domain do not serve the site's content

#### Scenario: Unverified domain cannot hijack a site
- **WHEN** a user binds a domain they do not control and does not publish the verification record
- **THEN** the domain never serves that user's site, regardless of DNS pointing to the platform

#### Scenario: Lost ownership is detected on re-check
- **WHEN** a periodic re-check finds that a previously verified domain no longer publishes the token
- **THEN** the system stops serving the site for that domain and marks the verification as failed

#### Scenario: DNS failure does not corrupt state
- **WHEN** the verification lookup fails due to a temporary DNS error
- **THEN** the domain keeps its previous verification state and the failure is reported to the owner

### Requirement: Administrative Verification Override
The system SHALL allow an administrator to mark a domain as verified or revoke its verification without the DNS record, recording the administrator, the reason and the timestamp of the action. An override SHALL be auditable and SHALL NOT bypass the ownership rule that a domain can be bound to only one site.

#### Scenario: Administrator approves a domain manually
- **WHEN** an administrator marks a pending domain as verified with a reason
- **THEN** the domain starts serving its site and an audit record captures who approved it, why and when

#### Scenario: Administrator revokes a domain
- **WHEN** an administrator revokes the verification of a domain
- **THEN** the domain stops serving the site and the revocation is recorded in the audit trail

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
