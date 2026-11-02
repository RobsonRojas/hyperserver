## ADDED Requirements

### Requirement: Panel served at the root of its host
The system SHALL serve the panel page when `/` is requested on the admin or user host, whether or not host-surface enforcement is enabled. A request for `/` on the `site` surface SHALL keep its existing behavior and SHALL NOT receive panel content.

#### Scenario: Admin host root without enforcement
- **WHEN** host-surface enforcement is off and a request for `/` arrives with `Host: admin.ideiasemacao.com.br`
- **THEN** the system responds `200 OK` with the panel page

#### Scenario: User host root without enforcement
- **WHEN** host-surface enforcement is off and a request for `/` arrives with `Host: usuario.ideiasemacao.com.br`
- **THEN** the system responds `200 OK` with the panel page

#### Scenario: Panel root with enforcement
- **WHEN** host-surface enforcement is on and a request for `/` arrives on a panel host
- **THEN** the system responds `200 OK` with the panel page, as before

#### Scenario: Site host root
- **WHEN** a request for `/` arrives with the `Host` of a hosted site
- **THEN** the system serves that site's home page, or `404 Not Found` if the host is not assigned, and never the panel

### Requirement: Error responses carry a body
The system SHALL send every error response it generates itself (4xx and 5xx) with a `Content-Type` and a non-empty body, so a browser renders a readable error instead of a connection-level failure.

#### Scenario: Unknown path on a panel host
- **WHEN** a request arrives on a panel host for a path the system does not serve
- **THEN** the system responds `404 Not Found` with a `Content-Type` header and a non-empty body

#### Scenario: Error body does not reveal other surfaces
- **WHEN** a route is requested on a surface that does not own it
- **THEN** the `404 Not Found` body is the same generic text used for any unknown path
