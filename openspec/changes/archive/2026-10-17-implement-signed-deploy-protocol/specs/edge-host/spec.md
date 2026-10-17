## ADDED Requirements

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
