# edge-routing Specification

## Purpose
Enables the C++ Edge Host to dynamically resolve and route incoming HTTP requests based on custom domains and subdomains configured by users.
## Requirements
### Requirement: Dynamic Host header routing
The system SHALL route incoming HTTP requests to the correct landing page payload by inspecting the `Host` HTTP header.

#### Scenario: Routing a known custom domain
- **WHEN** an HTTP request is received with a `Host` header matching a registered custom domain
- **THEN** the system serves the specific landing page content associated with that domain

#### Scenario: Routing a known subdomain
- **WHEN** an HTTP request is received with a `Host` header matching a registered subdomain (e.g., `promo.example.com`)
- **THEN** the system serves the specific landing page content associated with that subdomain

#### Scenario: Routing an unknown domain
- **WHEN** an HTTP request is received with a `Host` header that does not match any registered domain or subdomain
- **THEN** the system returns a 404 Not Found response

