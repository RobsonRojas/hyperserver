## MODIFIED Requirements

### Requirement: Zero-Copy Static Serving
The system SHALL serve static files with `sendfile(2)` directly from the file on disk, deriving the `Content-Type` from the file extension. The system SHALL serve the exact file addressed by the request, or a pre-generated compressed variant of it when the client advertises support for that encoding and the variant exists. When compression is negotiated the response SHALL include `Vary: Accept-Encoding`; when the client does not advertise a supported encoding, the system SHALL serve the uncompressed file.

#### Scenario: Requesting a static asset
- **WHEN** a client requests a generated asset such as `index.html`
- **THEN** the system serves that file via `sendfile(2)` with a `Content-Type` derived from its extension

#### Scenario: Compressed variant is negotiated
- **WHEN** a client requests `index.html` with `Accept-Encoding: br` and a pre-generated `.br` variant exists
- **THEN** the system serves the Brotli variant with the original content type and `Vary: Accept-Encoding`

#### Scenario: Encoding preference is respected
- **WHEN** a client advertises both Brotli and gzip and both variants exist
- **THEN** the system serves the Brotli variant

#### Scenario: No supported encoding falls back to plain file
- **WHEN** a client requests the asset without advertising a supported encoding
- **THEN** the system serves the uncompressed file

## ADDED Requirements

### Requirement: Conditional Requests and Cache Policy
The system SHALL emit a strong `ETag` for static responses and SHALL answer a request whose `If-None-Match` matches the current representation with `304 Not Modified` and no body. The system SHALL emit a cache policy suited to the content: revalidatable short-lived caching for HTML pages and long-lived immutable caching for fingerprinted assets. A conditional request SHALL still carry the security and negotiation headers appropriate to the response.

#### Scenario: Matching ETag returns not modified
- **WHEN** a client re-requests a page with the `ETag` previously received in `If-None-Match`
- **THEN** the system responds `304 Not Modified` without sending the file body

#### Scenario: Changed file yields new ETag
- **WHEN** a site is re-rendered and a page's content changes
- **THEN** the page's `ETag` changes and a conditional request with the old value receives the new content

#### Scenario: HTML is revalidated, fingerprinted assets are immutable
- **WHEN** a page and a fingerprinted asset are served
- **THEN** the HTML carries a short revalidatable cache policy and the fingerprinted asset carries a long-lived immutable policy
