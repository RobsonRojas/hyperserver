## ADDED Requirements

### Requirement: Certificates for platform hosts
The terminator SHALL serve valid certificates for the admin host, the user-panel host and every platform subdomain, using a wildcard certificate for the platform base domain obtained through an ACME DNS challenge. Certificates for customer custom domains SHALL be issued on demand only for domains the system reports as verified, so that arbitrary hostnames cannot trigger issuance.

#### Scenario: Panel hosts over HTTPS
- **WHEN** a browser requests `https://admin.ideiasemacao.com.br` or `https://usuario.ideiasemacao.com.br`
- **THEN** the terminator presents a valid certificate and proxies the request to the edge host with the original `Host`

#### Scenario: New platform subdomain needs no new issuance
- **WHEN** a site is assigned a new `<sub>.ideiasemacao.com.br`
- **THEN** it is served over HTTPS immediately under the wildcard certificate

#### Scenario: On-demand issuance only for verified domains
- **WHEN** a client sends a TLS handshake for a hostname that is not a verified custom domain nor under the platform base domain
- **THEN** the terminator refuses to issue a certificate for it
