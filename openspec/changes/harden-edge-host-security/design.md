## Context

See `proposal.md - Why` for the motivation. The relevant current state:

- `edge-host/src/main.cpp` reads a request, then serves static files by concatenating the
  request path onto a root directory (`admin-panel/`, `ai-landing-engine/output/`) with no
  confinement check.
- `edge-host/src/auth.h` hashes passwords with one hard-coded SHA-512 crypt salt for every
  account and has no place to store a per-account salt.
- Sessions are a `token`/`user_id` table with no expiry and the token stored verbatim.
- `sockets` and DB access are per-worker; the server forks `NUM_WORKERS` processes that each
  open their own SQLite connection. There is no shared memory between workers.

## Goals / Non-Goals

**Goals:**
- Make the exploitable issues found in review impossible: no file read outside the intended
  roots, no shared password salt, no token in API responses, no unbounded requests.
- Keep the change small and dependency-free, consistent with the existing C++/SQLite stack.
- Preserve all currently passing behavior in `tests/test_platform_api.py`.

**Non-Goals:**
- Introducing a reverse proxy, WAF, or external identity provider.
- Implementing the unimplemented TLS/ACME and compressed-asset promises in `edge-host`
  (tracked separately by the spec-alignment work).
- Distributed rate limiting across all workers (documented as a trade-off, see below).

## Decisions

**Path confinement via canonicalization + prefix check.** For each served path, build the
candidate, call `std::filesystem::weakly_canonical` on it and on the root, and serve only when
the canonical candidate is prefixed by the canonical root (with a separator boundary).
`weakly_canonical` resolves `..` and symlinks and tolerates non-existent files, unlike
`realpath`. Alternative rejected: manual `..` string filtering (bypassable via encoding and
symlinks).

**Per-account salt with lazy upgrade.** Add a nullable `password_salt` column. New hashes use a
random 16-byte salt encoded into the crypt `$6$` setting. On login, if an account still has the
legacy hash/salt, verify with the legacy method and transparently rewrite the row with a fresh
salted hash. Alternative rejected: forcing a global password reset (disruptive, unnecessary).

**Session tokens hashed at rest with an expiry.** Generate a 256-bit token from
`getrandom(2)`; store `SHA-512(token)` (via `crypt` with a fixed, non-secret settings string,
acceptable because the token is high-entropy) and an `expires_at` epoch. Authentication hashes
the presented token and matches. Add `expires_at`; rows without it (legacy) are treated as
expired. Purge expired rows in the existing retention routine. Alternative rejected: storing
the plaintext token (the current behavior).

**In-memory per-worker rate limiting.** A small token-bucket keyed by client IP + operation,
held per worker process. Simpler than a shared store and sufficient to blunt brute force;
documented limitation: the effective limit is roughly `NUM_WORKERS` times the configured value.

**Explicit development flag for reset echo.** The recovery handler writes the token to stderr
(out-of-band) always, and only includes it in the response when `EDGE_DEV_MODE=1`. The test
suite sets `EDGE_DEV_MODE=1`.

**Bounded intake.** Enforce a maximum header block, a maximum body length (from
`Content-Length`), and a receive timeout via `SO_RCVTIMEO`; respond `413`/`408` and close.

## Risks / Trade-offs

- [Per-worker rate-limit state weakens the limit] → use conservative thresholds and note the
  limitation; migrate to a SQLite-backed counter in a later change if needed.
- [Lazy salt upgrade leaves legacy hashes until next login] → acceptable; the legacy salt is
  not secret anyway, and every active user re-hashes on their next login.
- [`crypt` with a fixed settings string for token hashing] → safe because tokens are random,
  not user-chosen; revisit if a dedicated SHA-256 helper is preferred.
- [Invalidating existing sessions on deploy] → intended and safe; users re-authenticate once.
- [`SO_RCVTIMEO` granularity] → coarse (seconds); adequate for slowloris mitigation.

## Migration Plan

1. Ship migrations `008_add_password_salt.sql` (users.password_salt) and
   `009_add_session_expiry.sql` (sessions.expires_at). The runner already tolerates columns
   added by `sync_schema()`.
2. Deploy the new binary; the old session rows have no `expires_at` and are treated as expired,
   so all clients are logged out once.
3. Rollback: revert the binary; the extra columns are additive and ignored by the old code.

## Open Questions

None.
