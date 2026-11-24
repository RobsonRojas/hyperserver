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
The system SHALL present clear and actionable DNS configuration instructions in the custom-domain area for every configured domain, including exact TXT verification data and exact A/CNAME access records. The panel SHALL identify the current verification state and provide a verification action for domains pending or failed verification. Subdomains of the platform base domain SHALL not require custom DNS instructions.

#### Scenario: DNS instructions for root domain
- **WHEN** a user configures or views a root domain
- **THEN** the system displays the exact TXT record name and token, plus an A record instruction pointing to the configured Edge Host IP address

#### Scenario: DNS instructions for subdomain of a customer domain
- **WHEN** a user configures or views a subdomain of a customer domain
- **THEN** the system displays the exact TXT record name and token, plus a CNAME instruction pointing to the configured platform target or an A record instruction pointing to the Edge Host IP address

#### Scenario: Instructions reflect the configured domain
- **WHEN** a user views DNS instructions for a configured domain
- **THEN** the instructions name that exact domain and the platform's configured target address

#### Scenario: Instructions include the ownership record
- **WHEN** a user views DNS instructions for a domain pending or failed verification
- **THEN** the instructions include the exact TXT record name and token value required to prove ownership of that domain

#### Scenario: Platform subdomain needs no custom DNS instructions
- **WHEN** a user views a subdomain managed directly by the platform base domain
- **THEN** the panel does not show custom TXT, A or CNAME instructions for manual configuration

### Requirement: Domain Ownership Verification
The system SHALL require proof of control over a custom domain before serving it. On binding, the system SHALL generate a unique, unpredictable verification token for that domain and instruct the owner to publish it as a DNS TXT record under a dedicated verification name. The panel SHALL allow the owner to request verification, SHALL show the returned state and SHALL preserve the existing pending, verified and failed verification states. A verification attempt SHALL fail safely when DNS is unavailable, keeping the previous state.

#### Scenario: Owner verifies a domain from the panel
- **WHEN** the owner clicks the verification button after publishing the TXT record
- **THEN** the system performs the existing verification lookup and updates the displayed status and domain availability result

#### Scenario: Domain becomes active after verification
- **WHEN** the owner publishes the instructed TXT record and requests verification
- **THEN** the system marks the domain as verified and starts serving the site for that domain

#### Scenario: Missing or mismatched TXT record keeps the domain inactive
- **WHEN** verification is requested but the TXT record is absent or contains a different token
- **THEN** the panel reports the failed or pending outcome and the domain remains inactive

#### Scenario: Verification result is unavailable
- **WHEN** the verification lookup fails because DNS is unavailable
- **THEN** the panel reports the temporary lookup failure and keeps the previous verification state

#### Scenario: Verification is rate limited
- **WHEN** the owner requests verification too frequently
- **THEN** the system rejects the attempt with a clear rate-limit result and does not corrupt the domain state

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
