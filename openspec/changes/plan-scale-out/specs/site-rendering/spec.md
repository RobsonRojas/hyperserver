## ADDED Requirements

### Requirement: Versioned Publication to Shared Storage
In cluster mode the system SHALL publish each rendered site release to shared object storage under an immutable version identifier and SHALL expose the site through an active-version pointer, rather than requiring the generated files to live on the serving node's local disk. The rendered output SHALL remain identical from the visitor's perspective.

#### Scenario: Render publishes a version
- **WHEN** a site is rendered in cluster mode
- **THEN** its output is stored as an immutable version and the active pointer is updated only after the upload completes

#### Scenario: Visitor sees no difference
- **WHEN** a visitor requests a site served from shared storage
- **THEN** the response is the same static content, headers and status as in single-node mode

#### Scenario: Failed upload does not switch versions
- **WHEN** publishing a release fails part-way
- **THEN** the active pointer keeps the previous version and visitors are unaffected
