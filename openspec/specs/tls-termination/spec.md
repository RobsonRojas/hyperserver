# tls-termination Specification

## Purpose
Garante que todo tráfego de clientes finais — dashboard, API e sites multi-tenant — trafegue por HTTPS com certificados válidos emitidos e renovados automaticamente, sem intervenção manual.
## Requirements
### Requirement: HTTPS Front Termination
The system SHALL terminate TLS in a front-end terminator positioned between clients and the edge host, so that all HTTP routes (API, admin panel and tenant sites) are reachable over HTTPS. The edge host SHALL continue to serve plain HTTP on its internal port, reachable only from the terminator.

#### Scenario: API reachable over HTTPS
- **WHEN** a client sends an authenticated API request over HTTPS to the public endpoint
- **THEN** the request is terminated at the terminator, proxied to the edge host, and answered normally

#### Scenario: Tenant site served over HTTPS by SNI
- **WHEN** a browser requests a tenant domain with a valid certificate over HTTPS
- **THEN** the terminator terminates TLS for that SNI name and the edge host serves the correct tenant site based on the forwarded `Host` header

#### Scenario: Edge host is not publicly reachable on HTTP
- **WHEN** a client attempts to reach the edge host's internal HTTP port from outside the host
- **THEN** the connection is not accepted (the port binds to loopback or a private interface only)

### Requirement: Automatic Certificate Issuance and Renewal
The terminator SHALL obtain TLS certificates from an ACME authority automatically for every configured domain and SHALL renew them before expiry without operator action.

#### Scenario: First certificate issuance
- **WHEN** a new domain is added to the terminator's configuration and DNS points to the host
- **THEN** a valid certificate is issued and served without manual steps

#### Scenario: Renewal before expiry
- **WHEN** a certificate approaches its expiry date
- **THEN** the terminator renews it automatically and continues serving the renewed certificate

### Requirement: HTTP to HTTPS Redirect
The system SHALL redirect plain HTTP requests to the equivalent HTTPS URL, except ACME validation paths required for certificate issuance.

#### Scenario: Plain HTTP request is redirected
- **WHEN** a client requests a page over plain HTTP on the public port
- **THEN** the client receives a `301` (or `308`) redirect to the HTTPS URL

#### Scenario: ACME validation still works over HTTP
- **WHEN** the ACME authority requests a validation resource over plain HTTP during issuance or renewal
- **THEN** the terminator serves the validation resource instead of redirecting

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
