## MODIFIED Requirements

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
