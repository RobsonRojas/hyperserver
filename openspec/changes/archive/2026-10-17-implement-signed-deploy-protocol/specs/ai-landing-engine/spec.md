## MODIFIED Requirements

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
