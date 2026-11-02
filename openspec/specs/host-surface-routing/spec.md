# host-surface-routing Specification

## Purpose
Separa as superfícies da plataforma por host: painel administrativo, painel do usuário e sites hospedados, cada uma com suas rotas, subdomínios próprios da plataforma e sessões isoladas.
## Requirements
### Requirement: Host surface classification
The system SHALL classify every inbound request by its normalized `Host` into exactly one surface: `admin` when it equals the configured admin host, `user` when it equals the configured user-panel host, and `site` otherwise. The admin host, user host and platform base domain SHALL be configurable through the environment, defaulting to `admin.ideiasemacao.com.br`, `usuario.ideiasemacao.com.br` and `ideiasemacao.com.br`.

#### Scenario: Admin host
- **WHEN** a request arrives with `Host: admin.ideiasemacao.com.br`
- **THEN** the system handles it on the `admin` surface

#### Scenario: User panel host
- **WHEN** a request arrives with `Host: usuario.ideiasemacao.com.br`
- **THEN** the system handles it on the `user` surface

#### Scenario: Any other host
- **WHEN** a request arrives with any other `Host`
- **THEN** the system handles it on the `site` surface

### Requirement: Per-surface route allowlist
The system SHALL expose on each surface only the routes that belong to it. Admin routes (admin panel pages and `/api/admin/*`) SHALL be served only on the `admin` surface; user-panel pages and user API routes only on the `user` surface; generated site content, lead capture and public abuse/privacy pages only on the `site` surface. A route requested on a surface that does not own it SHALL receive `404 Not Found` without revealing that it exists elsewhere.

#### Scenario: Admin path on a site host
- **WHEN** a request for `/admin/` arrives with the `Host` of a hosted site
- **THEN** the system returns `404 Not Found` and serves no panel content

#### Scenario: Site content on the panel hosts
- **WHEN** a request for a site page arrives on `usuario.ideiasemacao.com.br` or `admin.ideiasemacao.com.br`
- **THEN** the system returns `404 Not Found`

#### Scenario: Admin API on the user host
- **WHEN** an authenticated admin calls `/api/admin/*` on `usuario.ideiasemacao.com.br`
- **THEN** the system returns `404 Not Found`

### Requirement: Platform subdomains for sites
The system SHALL serve a site at `<subdomain>.<platform base domain>` when that subdomain is assigned to the site. A subdomain SHALL be a single valid DNS label, unique across the platform, and SHALL NOT be a reserved label. Reserved labels SHALL include at least `admin`, `usuario`, `www`, `api`, `mail`, `static` and any label configured by the operator.

#### Scenario: Serving an assigned subdomain
- **WHEN** a request arrives for `loja.ideiasemacao.com.br` and `loja` is assigned to a site
- **THEN** the system serves that site's generated content

#### Scenario: Unassigned subdomain
- **WHEN** a request arrives for `naoexiste.ideiasemacao.com.br` and the label is not assigned
- **THEN** the system returns `404 Not Found`

#### Scenario: Reserved label is rejected
- **WHEN** a user tries to assign the subdomain `admin` or `usuario`
- **THEN** the system rejects the request with `400 Bad Request`

#### Scenario: Subdomain already taken
- **WHEN** a user tries to assign a subdomain already assigned to another site
- **THEN** the system rejects the request with `409 Conflict`

### Requirement: Session isolation between surfaces
The system SHALL bind each session token to the surface on which it was issued. A token issued on the admin surface SHALL be accepted only on the admin surface, and a token issued on the user surface only on the user surface; presenting it elsewhere SHALL be treated as unauthenticated. Panel tokens SHALL NOT be accepted on the site surface, where no authenticated API is exposed. A token issued before surface binding existed (no recorded surface) SHALL remain valid until it expires, so enabling host routing does not sign everyone out.

#### Scenario: Admin token on the user host
- **WHEN** a token issued on `admin.ideiasemacao.com.br` is presented to `usuario.ideiasemacao.com.br`
- **THEN** the system rejects it as unauthenticated with `401 Unauthorized`

#### Scenario: User token on the admin host
- **WHEN** a token issued on `usuario.ideiasemacao.com.br` is presented to `admin.ideiasemacao.com.br`
- **THEN** the system rejects it as unauthenticated with `401 Unauthorized`

#### Scenario: Token on a hosted site
- **WHEN** a request to a hosted site's host carries a panel token
- **THEN** the system ignores it and exposes no authenticated route

#### Scenario: Token issued before surface binding
- **WHEN** host routing is enabled and a token with no recorded surface is presented on a panel host
- **THEN** the system accepts it until its normal expiry

#### Scenario: Token on its own surface
- **WHEN** a token is presented on the surface that issued it
- **THEN** the system authenticates it normally
