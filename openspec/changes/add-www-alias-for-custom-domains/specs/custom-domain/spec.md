## ADDED Requirements

### Requirement: www alias for custom domains
The system SHALL serve `www.<domain>` with the same site as every bound custom domain `<domain>` that is not a platform subdomain, and SHALL allow a certificate to be issued for it, under the same verification state as `<domain>`.

#### Scenario: www of a verified domain is served
- **WHEN** `samarqand.org` is bound and verified and a request arrives for `www.samarqand.org`
- **THEN** the site of `samarqand.org` is served and the TLS ask for `www.samarqand.org` is approved

#### Scenario: www of an unverified domain is not served
- **WHEN** `<domain>` is pending or failed
- **THEN** `www.<domain>` is not served and the TLS ask is denied

#### Scenario: explicit www binding wins
- **WHEN** `www.<domain>` is itself bound to a site
- **THEN** that binding is used instead of the alias

### Requirement: www DNS check
The system SHALL let the owner of a custom domain check whether `www.<domain>` points to the platform, through `POST /api/domains/{domain}/www-check`, answering `dns_ok`, `wrong_target`, `missing` or `unavailable`, rate-limited per domain.

#### Scenario: owner checks www
- **WHEN** the owner requests the check and `www.<domain>` resolves to the platform address
- **THEN** the answer is 200 with `result` `dns_ok`

#### Scenario: not the owner
- **WHEN** another non-admin user requests the check
- **THEN** the answer is 403

#### Scenario: platform subdomain
- **WHEN** the check is requested for a platform subdomain
- **THEN** the answer is 400
