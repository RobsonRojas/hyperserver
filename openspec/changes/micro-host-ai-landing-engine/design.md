## Context

The edge host must serve 1,000+ domains on a 1 vCPU / 1024 MB VPS with a memory target of < 40 MB RSS at rest. The AI engine runs externally to prevent inference from exhausting the edge host's resources. See `proposal.md` for full motivation.

## Goals / Non-Goals

**Goals:**
- Guarantee process recovery < 2ms using isolated worker processes.
- Achieve $O(1)$ routing domain resolution for SNI and HTTP routing.
- Execute Zero-Copy static asset serving using `sendfile` or `copy_file_range`.
- Strictly enforce JSON schema output from LLM for the Landing Engine.
- Ensure atomic and secure deploys using HMAC over tarballs.

**Non-Goals:**
- Supporting arbitrary server-side logic (e.g., PHP, Node.js) on the edge host.
- Implementing a database on the edge host (it's completely static).

## Decisions

**Decision 1: Master-Worker Architecture with `sigaltstack`**
- **Rationale:** To isolate crashes, workers run unprivileged and use `sigaltstack` to catch `SIGSEGV` and exit cleanly `_exit(139)`, allowing the Master to `waitpid` and immediately fork a replacement in < 2ms.
- **Alternatives:** Threaded architecture (rejected due to crash propagation), pure async event loop without separate processes (rejected because a panic/segfault brings down the entire server).

**Decision 2: Zero-Copy Serving with pre-compressed assets**
- **Rationale:** Using `sendfile` avoids copying data to userspace. Compressing files at generation time (`.gz`, `.br`) saves CPU cycles at runtime.
- **Alternatives:** On-the-fly compression (rejected due to CPU overhead on a 1 vCPU VPS).

**Decision 3: strict JSON Schema Validation for AI Generation**
- **Rationale:** The LLM generates a JSON structure, not HTML. This prevents malformed HTML, enables SEO injection, and standardizes atomic CSS. The schema strictly requires SEO fields.
- **Alternatives:** Generating HTML directly (rejected due to security risks like XSS and high probability of broken layouts).

**Decision 4: Atomic Deploy via Tarball and Symlinks**
- **Rationale:** The AI Engine POSTs a signed tarball (`HMAC-SHA256`). The host unpacks it and uses `renameat2(..., RENAME_EXCHANGE)` to swap the `current` symlink. This guarantees no downtime during updates.
- **Alternatives:** Rsync or FTP (rejected because they aren't atomic and leave the site in a partially updated state).

## Risks / Trade-offs

- **Risk:** High memory usage due to too many worker processes.
  - **Mitigation:** Limit memory per worker via `setrlimit(RLIMIT_AS)`.
- **Risk:** LLM hallucination despite JSON Schema.
  - **Mitigation:** Strict schema validation in the Engine; retry logic if parsing fails before hitting the host.
