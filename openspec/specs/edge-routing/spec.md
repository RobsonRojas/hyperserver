# edge-routing Specification

## Purpose
Enables the C++ Edge Host to dynamically resolve and route incoming HTTP requests based on custom domains and subdomains configured by users.
## Requirements
### Requirement: Dynamic Host header routing
The system SHALL route incoming HTTP requests by inspecting the `Host` HTTP header, first resolving the request's surface (admin, user or site) and then, for the site surface, resolving the target landing page payload from a verified custom domain or an assigned platform subdomain.

#### Scenario: Routing a known custom domain
- **WHEN** an HTTP request is received with a `Host` header matching a registered and verified custom domain
- **THEN** the system serves the specific landing page content associated with that domain

#### Scenario: Routing a known platform subdomain
- **WHEN** an HTTP request is received with a `Host` header matching an assigned platform subdomain (e.g., `loja.ideiasemacao.com.br`)
- **THEN** the system serves the specific landing page content associated with that subdomain

#### Scenario: Routing a panel host
- **WHEN** an HTTP request is received with the admin or user panel host
- **THEN** the system routes it to that surface and never to a site

#### Scenario: Routing an unknown domain
- **WHEN** an HTTP request is received with a `Host` header that does not match any panel host, registered domain or assigned subdomain
- **THEN** the system returns a 404 Not Found response
