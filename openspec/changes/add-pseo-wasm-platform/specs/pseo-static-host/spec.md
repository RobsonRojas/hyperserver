## ADDED Requirements

### Requirement: Page host daemon
The system SHALL provide a C++ daemon that listens on a Unix socket, maps tenant `.pack` files with `mmap` and answers each request with the page stored in the pack, copying only the page bytes and performing no read of the page content through `read()` during the request.

#### Scenario: Resident page
- **WHEN** a request arrives for a tenant whose pack is mapped
- **THEN** the daemon returns the page with status 200, correct `Content-Type` and cache headers, gzip when the client accepts it, and no file read for the page

#### Scenario: Unknown tenant or slug
- **WHEN** the tenant or slug has no pack or page
- **THEN** the daemon returns 404 and maps nothing

### Requirement: LRU pool of mapped packs
The daemon SHALL keep mapped packs in an LRU pool bounded by a configurable budget of mapped bytes, SHALL unmap the least recently used packs when the budget is exceeded, and SHALL map evicted packs again on demand.

#### Scenario: Eviction under budget
- **WHEN** the mapped bytes exceed the budget
- **THEN** the least recently used packs are unmapped and their files stay on disk

#### Scenario: Cold load
- **WHEN** a request hits a tenant that is not mapped
- **THEN** the pack is mapped, validated, served and re-enters the pool

### Requirement: Artifact verification
Before serving a pack the daemon SHALL check its format version, size and sha256 against its `.meta.json`, and SHALL validate the structure of the mapped file (every offset and length inside the file, slugs well formed and ordered), refusing a pack that fails.

#### Scenario: Tampered or corrupt pack
- **WHEN** the pack does not match its metadata, has another format version, or has offsets outside the file
- **THEN** the daemon returns 502 for that tenant, reports the reason, does not read outside the mapping, and other tenants are unaffected

#### Scenario: File changed after verification
- **WHEN** the mapped file no longer validates although it matched at verification
- **THEN** the request fails with 500 and the pack is not served, and it is checked again on the next request

### Requirement: Edge routing contract
The daemon SHALL read tenant and slug from headers set by the terminator (not from client-controlled input), SHALL reject requests lacking them or with characters outside `[a-z0-9-]`, and SHALL accept only GET and HEAD.

#### Scenario: Forged header
- **WHEN** a client sends its own tenant header through the public port
- **THEN** the terminator overwrites it and the daemon only trusts the Unix socket peer

### Requirement: Density and latency targets
The platform SHALL be benchmarked with at least 3,000 active tenants on 1 vCPU and 1 GB RAM, and the results (resident memory, p50/p99 latency at the daemon and at the terminator) SHALL be recorded.

#### Scenario: Benchmark report
- **WHEN** the benchmark is run
- **THEN** it reports whether the 3,000-tenant target fits in memory and the measured latencies, and fails the check if resident memory exceeds 1 GB
