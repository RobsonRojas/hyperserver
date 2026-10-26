## Purpose

Packages the platform as reproducible, versioned container images and a composable runtime, so that any environment runs the same artifacts with persistent data and a predictable startup.

## ADDED Requirements

### Requirement: Reproducible Multi-Stage Image
The system SHALL provide a multi-stage container build that compiles the edge host and the engine in a build stage and produces a minimal runtime image containing only the binaries, engine code, required runtime libraries and operational assets. The build SHALL pin its base images and toolchain versions, SHALL run the service as a non-root user, SHALL NOT embed secrets or credentials in any layer, and SHALL expose a health check.

#### Scenario: Image builds from a clean checkout
- **WHEN** the image is built from a clean checkout without local artifacts
- **THEN** the build completes using only versioned inputs and produces a runnable image

#### Scenario: Runtime image contains no secrets
- **WHEN** the image layers and environment are inspected
- **THEN** no credential, API key or private key is present

#### Scenario: Service runs unprivileged
- **WHEN** the container starts
- **THEN** the edge process runs as a non-root user and still serves the configured port

#### Scenario: Health check reflects readiness
- **WHEN** the container is started and the edge is accepting requests
- **THEN** its health check succeeds against the internal health endpoint

### Requirement: Composable Runtime With Persistent Data
The system SHALL provide a composition that runs the edge host and the TLS terminator as separate services on an internal network, mounting persistent volumes for the database, generated sites and certificates. Restarting or recreating a container SHALL preserve platform data, and the public surface SHALL remain HTTPS-only.

#### Scenario: Data survives container recreation
- **WHEN** the edge container is recreated with the same volumes
- **THEN** users, sites and domains remain available

#### Scenario: Only the terminator is publicly exposed
- **WHEN** the composition is running
- **THEN** the edge port is reachable only on the internal network and the public ports are served by the TLS terminator

#### Scenario: Service restarts on failure
- **WHEN** a service exits unexpectedly
- **THEN** the composition restarts it and the platform recovers without manual intervention

### Requirement: Versioned Image and Rollback
The system SHALL publish images identified by an immutable version derived from the release, and SHALL allow running the previous version by changing only the image reference while keeping the same data volumes.

#### Scenario: Rollback to the previous image
- **WHEN** a new image version misbehaves and the previous version reference is restored
- **THEN** the platform starts on the previous version against the same data

#### Scenario: Version is observable
- **WHEN** the running service is queried for its version
- **THEN** it reports the immutable image version in use
