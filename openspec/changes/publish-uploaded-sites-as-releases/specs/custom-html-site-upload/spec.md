## ADDED Requirements

### Requirement: Uploaded Sites Are Available On Every Node
When shared releases are enabled, the system SHALL publish an uploaded site as a release after writing it, so every node of the cluster serves it. The files SHALL replace the site's live directory atomically: a request never sees a partial site.

#### Scenario: Another node serves the uploaded site
- **WHEN** a site is uploaded through one node and another node synchronizes
- **THEN** the other node serves the same files, verified against the release manifest

#### Scenario: No partial site during the write
- **WHEN** an upload is being written
- **THEN** requests for the site get either the previous files or the complete new ones, never a mix

#### Scenario: Releases disabled
- **WHEN** shared releases are not enabled
- **THEN** the upload behaves as before and no release is created

### Requirement: Release Failure Does Not Lose The Upload
If publishing the release fails after the files were written, the system SHALL keep the site live on the node that received it, SHALL report the failure in the response, and SHALL NOT report the site as available on other nodes.

#### Scenario: Storage unavailable
- **WHEN** the shared storage rejects the release
- **THEN** the site stays up locally, the response carries the release error, and the next successful publish converges the nodes

### Requirement: Concurrent Publishing Of One Site Is Fenced
The system SHALL hold a lease on the site while publishing, and a holder whose lease is no longer current SHALL write nothing.

#### Scenario: Stale holder
- **WHEN** a publisher stalls past its lease and another publisher takes over
- **THEN** the stalled publisher's files are discarded and the newer release stays active

### Requirement: Deleting An Uploaded Site Removes Its Releases
Deleting a site SHALL remove its releases and pointer from the shared storage when releases are enabled, so no node serves it after its next synchronization.

#### Scenario: Deleted site does not come back
- **WHEN** an owner deletes an uploaded site and another node synchronizes
- **THEN** that node no longer serves the site

### Requirement: Existing Uploaded Sites Can Be Published
The system SHALL provide a repeatable operation that publishes the current files of every uploaded site as its first release, without changing the files.

#### Scenario: Backfill is idempotent
- **WHEN** the operation runs twice
- **THEN** sites already published are left alone and the files are unchanged
