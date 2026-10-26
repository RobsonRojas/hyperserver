# ai-landing-engine Specification

## Purpose
Generates static HTML sites from templates and structured site data, validated against a strict data schema. An optional LLM customizer (see `ai-site-customizer`) turns free-text instructions into calls from a closed tool catalog; the deterministic path works without it.
## Requirements
### Requirement: JSON Schema Validation
The system MUST validate site data against the predefined data schema before rendering, and MUST validate every tool call proposed by the LLM against the tool contract before executing it.

#### Scenario: Invalid LLM output
- **WHEN** the LLM proposes a tool call with an unknown tool name or invalid arguments
- **THEN** the call is rejected, the site stays unchanged, and the request reports no change

### Requirement: Static Site Assembly
The system SHALL compile the validated JSON into semantic HTML5 and inline atomic CSS (under 12 KB).

#### Scenario: Assembly of hero section
- **WHEN** the JSON specifies a hero section with a primary color
- **THEN** the engine outputs a `<section>` tag with inline CSS applying the primary color.

### Requirement: Atomic Deploy Protocol
The engine MUST package the generated assets into a tarball and send it to the edge host via an authenticated webhook. The request MUST carry an HMAC-SHA256 signature of the timestamp and body (`X-Tenant-Signature`) and a timestamp (`X-Tenant-Timestamp`). The host MUST reject a deploy whose signature is missing, malformed or invalid, or whose timestamp is outside the accepted replay window. On acceptance the host MUST replace the site's output atomically so that no request ever observes a partial release.

#### Scenario: Deployment to Host
- **WHEN** the tarball is successfully generated and signed
- **THEN** the host validates the HMAC and timestamp, extracts the files into a staging directory, and atomically replaces the site's output directory

#### Scenario: Invalid signature is rejected
- **WHEN** a deploy request arrives with a missing or incorrect signature
- **THEN** the host responds `401 Unauthorized` and does not modify the site's output

#### Scenario: Replayed signature is rejected
- **WHEN** a deploy request arrives with a timestamp outside the accepted window
- **THEN** the host responds `401 Unauthorized` and does not modify the site's output

#### Scenario: No partial release is served
- **WHEN** extraction or validation fails before the swap
- **THEN** the site continues to serve its previous release unchanged

