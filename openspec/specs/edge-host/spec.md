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
through the environment. The timestamp SHALL be within the accepted replay window and SHALL NOT
be in the future beyond a short clock-skew tolerance. The system SHALL extract the archive only into a staging directory,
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

#### Scenario: Future timestamp is rejected
- **WHEN** a deploy request arrives with a timestamp ahead of the server clock by more than the clock-skew tolerance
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

### Requirement: Security Response Headers
The system SHALL attach security headers to every HTTP response, including HTML, API and error
responses: a nosniff content-type policy, a framing policy that prevents the panel and sites from
being embedded by untrusted origins, a referrer policy, and a permissions policy that disables
sensitive browser features not used by the product. When a response is served over HTTPS, the
system SHALL also send a strict transport security policy. The content security policy SHALL be
compatible with the generated sites and the panel and SHALL forbid framing and object embedding.

#### Scenario: Headers are present on HTML responses
- **WHEN** a visitor requests a generated page
- **THEN** the response carries the nosniff, framing, referrer and permissions policies

#### Scenario: Headers are present on API and error responses
- **WHEN** an API call fails with `401` or an unknown host returns `404`
- **THEN** the response still carries the security headers

#### Scenario: Transport security only over HTTPS
- **WHEN** a response is served over HTTPS
- **THEN** it includes the strict transport security policy; when served over plain HTTP in development, it does not

#### Scenario: Framing is blocked
- **WHEN** a third-party page attempts to embed the panel or a hosted site in a frame
- **THEN** the browser refuses to render it because of the framing policy

### Requirement: HTTP Request Parsing Compatibility
The system SHALL parse HTTP requests in a way that is compatible with real clients: header names
SHALL be matched case-insensitively, both CRLF and bare LF SHALL be accepted as line terminators,
optional whitespace around values SHALL be trimmed, and duplicate headers SHALL be combined or
handled deterministically. A request that is syntactically malformed SHALL be rejected with
`400 Bad Request` without terminating the worker.

#### Scenario: Lowercase header names are routed
- **WHEN** a request arrives with `host:` in lowercase
- **THEN** the system routes it to the same site as an equivalent `Host:` header

#### Scenario: Bare LF line endings are accepted
- **WHEN** a client sends a well-formed request terminated with LF instead of CRLF
- **THEN** the system processes the request normally

#### Scenario: Malformed request is rejected without crashing
- **WHEN** a client sends a syntactically invalid request line or header block
- **THEN** the system responds `400 Bad Request` and the worker keeps serving subsequent connections

#### Scenario: Duplicate headers are deterministic
- **WHEN** a request contains the same header more than once
- **THEN** the system applies a single documented interpretation and does not misroute the request

### Requirement: Shell-Free Engine Execution
The system SHALL invoke site-generation and mailer subprocesses without an intermediate shell,
using an explicit argument vector built only from validated values. No user-controlled value SHALL
be interpolated into a command string. A subprocess failure SHALL produce a controlled error
without exposing the command line or environment.

#### Scenario: Metacharacters are treated as data
- **WHEN** a domain or path containing shell metacharacters reaches an engine invocation
- **THEN** the characters are passed as literal arguments and no additional command is executed

#### Scenario: Engine failure is contained
- **WHEN** the engine exits with a non-zero status
- **THEN** the request receives a controlled error and the server does not expose the invoked command line

