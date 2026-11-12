## ADDED Requirements

### Requirement: Wildcard certificate and pSEO forwarding
The terminator SHALL obtain a wildcard certificate for the configured pSEO base domain, SHALL extract tenant and slug from the host and path, SHALL set them in headers overwriting any client-provided values, and SHALL forward pSEO traffic to the Wasm host daemon over a Unix socket.

#### Scenario: Subdomain request
- **WHEN** a client requests `https://encanador-curitiba.seudominio.com/centro`
- **THEN** the terminator serves TLS with the wildcard certificate and forwards tenant `encanador-curitiba` and slug `centro` to the daemon over the Unix socket

#### Scenario: Daemon down
- **WHEN** the Unix socket is unavailable
- **THEN** the terminator returns 502 and existing non-pSEO routes keep working
