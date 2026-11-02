# platform-page-host-scope Specification

## Purpose
Limita as páginas de marketing da plataforma aos hosts da plataforma.
## Requirements
### Requirement: Marketing pages only on platform hosts
The system SHALL serve the platform's marketing pages only when the request host is a platform host, and SHALL leave the same paths to the customer's site on a customer custom domain.

#### Scenario: Customer domain
- **WHEN** a request for a marketing path arrives on a verified customer custom domain
- **THEN** the response comes from the customer's site, or its 404, and never from the platform pages

#### Scenario: Platform host
- **WHEN** the same path is requested on a platform host
- **THEN** the marketing page is served

