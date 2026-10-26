# edge-host Specification

## Purpose
Provides a highly resilient, multi-tenant HTTP edge server with low memory footprint. Requests are routed by the `Host` header; TLS is terminated by Caddy in front of it.
## Requirements
### Requirement: Process Isolation and Crash Recovery
The system SHALL isolate worker processes from the supervisor. If a worker crashes, the supervisor SHALL spawn a replacement worker and continue accepting connections without affecting other in-flight requests.

#### Scenario: Worker segfault
- **WHEN** a worker process encounters a segmentation fault
- **THEN** it logs to stderr, exits cleanly, and the supervisor spawns a replacement worker that continues serving requests

### Requirement: Host Routing and TLS Termination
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

### Requirement: Signed Deploy Webhook
The system SHALL expose a deploy webhook that accepts a release tarball only when it carries a
valid HMAC-SHA256 signature over its timestamp and body, using a shared secret configured
through the environment. The system SHALL extract the archive only into a staging directory,
rejecting archive entries that would escape it, and SHALL atomically replace the target site's
output directory only after extraction succeeds.

#### Scenario: Valid signed deploy replaces the site
- **WHEN** a deploy request arrives with a valid signature, an acceptable timestamp and a well-formed archive
- **THEN** the site's output directory is atomically replaced and the new content is served

#### Scenario: Missing or invalid signature is rejected
- **WHEN** a deploy request arrives without a signature or with an invalid one
- **THEN** the system responds `401 Unauthorized` and the site's output is unchanged

#### Scenario: Stale timestamp is rejected
- **WHEN** a deploy request arrives with a timestamp outside the accepted replay window
- **THEN** the system responds `401 Unauthorized` and the site's output is unchanged

#### Scenario: Archive traversal is blocked
- **WHEN** an archive contains an entry whose path escapes the staging directory
- **THEN** the system aborts the deploy and the site's output is unchanged

### Requirement: Bounded Request Intake
The system SHALL bound the size and duration of every inbound request: it SHALL cap the
request headers and body size, and SHALL apply a read timeout. A request that exceeds a size
bound SHALL receive `413 Payload Too Large`; a request that stops sending before completion
SHALL receive `408 Request Timeout`; in both cases the connection is closed.

#### Scenario: Oversized body is rejected
- **WHEN** a client sends a body larger than the configured maximum
- **THEN** the system responds `413 Payload Too Large` and closes the connection

#### Scenario: Slow request times out
- **WHEN** a client opens a connection and sends the headers but stalls before the body is complete
- **THEN** the system responds `408 Request Timeout` and closes the connection

#### Scenario: Normal request is unaffected
- **WHEN** a client sends a well-formed request within the bounds
- **THEN** the system processes it normally
