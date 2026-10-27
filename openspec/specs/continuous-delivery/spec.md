# continuous-delivery Specification

## Purpose
Garante que cada alteração seja compilada e testada automaticamente antes de qualquer deploy, e que releases sejam versionadas, reproduzíveis e publicadas como artefatos assinados.
## Requirements
### Requirement: Continuous Integration on Every Change
The project SHALL have a CI pipeline that, on every push and pull request, builds the edge host in Release mode and runs the full automated test suite (platform API E2E tests, migration tests and landing-engine tests). A change that fails to build or breaks any test SHALL be reported as failed.

#### Scenario: Push with a regression fails CI
- **WHEN** a push introduces a change that breaks an existing test
- **THEN** the pipeline reports failure and identifies the failing test

#### Scenario: Healthy change passes CI
- **WHEN** a push builds cleanly and all tests pass
- **THEN** the pipeline reports success

### Requirement: Toolchain Parity
CI SHALL compile with the same compiler standard and build type used in production deployment (C++23, Release), so that build breakage is caught before it reaches the server.

#### Scenario: Standard violation is caught in CI
- **WHEN** a change relies on a language feature not enabled by the production build configuration
- **THEN** CI fails at build time rather than at deploy time

### Requirement: Versioned Releases
The project SHALL produce versioned releases from git tags: each tag SHALL build the edge host and package the deployable artifacts (binary plus engine) into a versioned archive with a checksum, published as a release artifact.

#### Scenario: Tagged release publishes artifacts
- **WHEN** a version tag is pushed
- **THEN** a release is created containing the versioned deployable archive and its checksum

#### Scenario: Release artifact is verifiable
- **WHEN** an operator downloads a published release archive
- **THEN** its checksum matches the published value, and it can be deployed through the existing signed deploy protocol

