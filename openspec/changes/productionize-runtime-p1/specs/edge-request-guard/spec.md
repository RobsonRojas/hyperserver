## ADDED Requirements

### Requirement: Global Rate Limiting Across Workers
The system SHALL enforce rate limits over a counter shared by all worker processes, so that
the effective limit for a client matches the configured limit regardless of which worker handles
a request. The shared counter SHALL be updated atomically, SHALL expire windows without requiring
a restart, and SHALL preserve the existing granularity by client and operation.

#### Scenario: Limit is not multiplied by worker count
- **WHEN** a client sends requests spread across all workers until the configured limit is reached
- **THEN** the next request is rejected with `429 Too Many Requests`, independent of worker assignment

#### Scenario: Window resets for all workers
- **WHEN** the rate-limit window elapses
- **THEN** every worker observes the reset and admits requests again

#### Scenario: Worker crash does not reset counters
- **WHEN** a worker crashes and is respawned while a client is being throttled
- **THEN** the client remains throttled for the remainder of the window

#### Scenario: Counters are not shared between distinct clients
- **WHEN** two clients send requests concurrently
- **THEN** one client's traffic does not consume the other client's allowance
