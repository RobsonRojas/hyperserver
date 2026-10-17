## MODIFIED Requirements

### Requirement: Process Isolation and Crash Recovery
The system SHALL isolate worker processes from the supervisor. If a worker crashes, the supervisor SHALL spawn a replacement worker and continue accepting connections without affecting other in-flight requests.

#### Scenario: Worker segfault
- **WHEN** a worker process encounters a segmentation fault
- **THEN** it logs to stderr, exits cleanly, and the supervisor spawns a replacement worker that continues serving requests

### Requirement: Dynamic SNI and TLS Certificates
The system SHALL route incoming HTTP requests by the `Host` header. TLS/HTTPS termination is provided by a front-end terminator that maps the requested SNI name to the edge host; the edge host itself serves HTTP. Inline certificate issuance (ACME HTTP-01) is out of scope for the current release.

#### Scenario: Routing a mapped host
- **WHEN** an HTTP request arrives with a `Host` header for a mapped domain
- **THEN** the edge host serves that domain's generated output

#### Scenario: Unknown host request
- **WHEN** an HTTP request arrives with a `Host` header that matches no generated output
- **THEN** the system returns `404 Not Found`

### Requirement: Zero-Copy Static Serving
The system SHALL serve static files with `sendfile(2)` directly from the file on disk, deriving the `Content-Type` from the file extension. The system SHALL serve the exact file addressed by the request and SHALL NOT perform automatic pre-compressed variant negotiation.

#### Scenario: Requesting a static asset
- **WHEN** a client requests a generated asset such as `index.html`
- **THEN** the system serves that file via `sendfile(2)` with a `Content-Type` derived from its extension

#### Scenario: No pre-compressed negotiation
- **WHEN** a client requests `index.html` with `Accept-Encoding: br`
- **THEN** the system returns the plain `index.html` because no compressed variant is negotiated
