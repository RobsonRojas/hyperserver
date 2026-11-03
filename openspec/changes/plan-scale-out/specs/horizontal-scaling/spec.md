## Purpose

Removes the single-node ceiling by externalizing metadata and published site output, coordinating work across nodes and making serving nodes stateless, while keeping the low-cost single-node mode as the default.

## ADDED Requirements

### Requirement: External Metadata Store
The system SHALL support storing platform metadata — users, sites, domains, jobs, sessions and plans — in an external relational database in cluster mode, through the same repository contract and migration mechanism used for the embedded database. The single-node mode SHALL continue to use the embedded database without behavior change.

#### Scenario: Cluster mode uses the external database
- **WHEN** the platform runs in cluster mode
- **THEN** metadata reads and writes go to the external database and are visible to every node

#### Scenario: Single-node mode is unchanged
- **WHEN** the platform runs in single-node mode
- **THEN** it uses the embedded database with the same behavior as before

#### Scenario: Migrations are consistent
- **WHEN** a schema migration is applied in cluster mode
- **THEN** it runs once under a lock and all nodes observe the new schema

### Requirement: Shared Versioned Site Output
The system SHALL publish each successful site release as an immutable, versioned object set in S3-compatible storage, and SHALL switch the site's active pointer atomically after publication. Nodes SHALL serve the active release through a local cache with invalidation, and no node SHALL require the publisher's local disk to serve the site.

#### Scenario: Any node serves a published site
- **WHEN** a site is published by one node
- **THEN** another node serves the same release without copying files from the publisher

#### Scenario: Pointer switch is atomic
- **WHEN** a new release is published
- **THEN** requests observe either the previous or the new complete release, never a partial mix

#### Scenario: Cache serves without storage round-trip
- **WHEN** a node has cached a release
- **THEN** it serves static files locally and revalidates the active pointer cheaply

#### Scenario: Rollback restores a previous release
- **WHEN** the active pointer is moved back to a previous release
- **THEN** nodes serve that release again

### Requirement: Distributed Coordination
The system SHALL coordinate site generation, deployment and rate limiting across nodes using shared locks with fencing, so that two nodes cannot publish the same site concurrently and a stalled lock holder cannot corrupt a later release. Stale locks SHALL be recoverable without manual intervention.

#### Scenario: Concurrent deploys are serialized
- **WHEN** two nodes attempt to publish the same site at the same time
- **THEN** only one holds the lock and the other waits or is rejected, and no partial release is published

#### Scenario: Stale lock is recovered
- **WHEN** the holder of a site lock stops responding
- **THEN** the lock expires and another node can safely take over

#### Scenario: Rate limits are shared
- **WHEN** a client sends requests to different nodes
- **THEN** the configured limit applies across the cluster

### Requirement: Stateless Serving Nodes
Any serving node SHALL be able to answer a request for any host and user session, without node affinity. Nodes SHALL support health checks and graceful draining, and removing a node SHALL NOT terminate in-flight responses abruptly.

#### Scenario: Request lands on any node
- **WHEN** a request for a site or an authenticated API call reaches any node
- **THEN** the node serves it correctly without redirecting for affinity

#### Scenario: Node drains gracefully
- **WHEN** a node is removed from service
- **THEN** in-flight requests complete and new traffic is routed elsewhere

### Requirement: Online Migration and Rollback
The system SHALL support migrating a running single-node deployment to cluster mode without downtime, with verification of data consistency, and SHALL allow rollback to single-node mode with the data preserved.

#### Scenario: Migration preserves data
- **WHEN** a deployment is migrated to cluster mode
- **THEN** users, sites, domains and published releases remain available and consistent

#### Scenario: Verification detects divergence
- **WHEN** migration verification compares source and target
- **THEN** any divergence is reported before traffic is fully switched

#### Scenario: Rollback is possible
- **WHEN** cluster mode must be abandoned
- **THEN** the deployment returns to single-node mode with data intact
