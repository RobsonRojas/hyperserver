# edge-host Specification

## Purpose
Provides a highly resilient, multi-tenant HTTP edge server with low memory footprint and dynamic SNI support.
## Requirements
### Requirement: Process Isolation and Crash Recovery
The system SHALL isolate worker processes from the supervisor. If a worker crashes, the supervisor MUST spawn a new worker in less than 2 milliseconds without affecting other connections or the main routing table.

#### Scenario: Worker segfault
- **WHEN** a worker process encounters a segmentation fault
- **THEN** it responds with a static 500 error, logs to stderr, exits cleanly, and the supervisor replaces it immediately.

### Requirement: Dynamic SNI and TLS Certificates
The system SHALL route incoming requests dynamically based on the SNI extension and retrieve or issue Let's Encrypt / ZeroSSL certificates without traffic interruption.

#### Scenario: Unknown domain request
- **WHEN** a request arrives for a mapped domain lacking a cached certificate
- **THEN** the system triggers the ACME HTTP-01 challenge inline and caches the resulting certificate.

### Requirement: Zero-Copy Static Serving
The system SHALL serve static assets directly from the kernel page cache to the network socket, supporting pre-compressed `.gz` and `.br` files.

#### Scenario: Requesting static asset
- **WHEN** a client requests an asset like `index.html` with `Accept-Encoding: br`
- **THEN** the system serves `index.html.br` via `sendfile(2)` without userspace copy.

