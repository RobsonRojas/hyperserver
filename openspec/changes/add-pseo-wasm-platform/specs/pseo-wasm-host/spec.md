## ADDED Requirements

### Requirement: Wasmtime host daemon
The system SHALL provide a C++ daemon that listens on a Unix socket, loads `.cwasm` artifacts with the Wasmtime C API and answers each request with the page embedded in the artifact, performing no file read during the request when the instance is resident.

#### Scenario: Resident page
- **WHEN** a request arrives for a tenant whose instance is in the pool
- **THEN** the daemon returns the page with status 200, correct `Content-Type` and cache headers, without any `read()` on page assets

#### Scenario: Unknown tenant or slug
- **WHEN** the tenant or slug has no artifact
- **THEN** the daemon returns 404 and does not instantiate anything

### Requirement: LRU instance pool with mmap
The daemon SHALL keep resident instances in an LRU pool bounded by a configurable memory budget, SHALL evict idle instances, and SHALL load evicted artifacts on demand by `mmap` of the `.cwasm` file.

#### Scenario: Eviction under budget
- **WHEN** resident memory exceeds the budget
- **THEN** the least recently used instances are released and their artifacts stay on disk

#### Scenario: Cold load
- **WHEN** a request hits an evicted tenant
- **THEN** the artifact is mapped, instantiated and served, and the instance re-enters the pool

### Requirement: Tenant isolation
Each tenant SHALL run in its own Wasm instance with its own linear memory, with no WASI capabilities (no filesystem, network or environment) and with limits on memory, fuel or epoch time per request.

#### Scenario: Runaway page code
- **WHEN** an instance exceeds its time or memory limit
- **THEN** the request is aborted with 500, the instance is discarded, and other tenants are unaffected

#### Scenario: Artifact compatibility
- **WHEN** an artifact was compiled by an incompatible Wasmtime version or CPU feature set
- **THEN** the daemon refuses to load it and reports the mismatch

### Requirement: Edge routing contract
The daemon SHALL read tenant and slug from headers set by the terminator (not from client-controlled input), and SHALL reject requests lacking them.

#### Scenario: Forged header
- **WHEN** a client sends its own tenant header through the public port
- **THEN** the terminator overwrites it and the daemon only trusts the Unix socket peer

### Requirement: Density and latency targets
The platform SHALL be benchmarked with at least 3,000 active pages on 1 vCPU and 1 GB RAM, and the results (resident memory, p50/p99 latency at the daemon and at the terminator) SHALL be recorded.

#### Scenario: Benchmark report
- **WHEN** the benchmark is run
- **THEN** it reports whether the 3,000-page target fits in memory and the measured latencies, and fails the check if resident memory exceeds 1 GB
