## Context

See `proposal.md - Why`. Current state:

- `edge-host/src/main.cpp` has `verify_hmac` (returns `true`) and `atomic_swap` (body commented
  out) that are never called; there is no deploy route.
- Sites are served from `ai-landing-engine/output/<domain>/` by both path and Host.
- `ai-landing-engine/main.py` has a webhook-signature generation stub.
- The project links no crypto library today; passwords use the libc `crypt`.

## Goals / Non-Goals

**Goals:**
- A deploy path that is authenticated (HMAC + timestamp), safe (no archive traversal) and
  atomic (no partial release served).
- Keep the existing serving layout (`output/<domain>/`) so the rest of the platform is
  unaffected.

**Non-Goals:**
- TLS for the webhook transport (handled by the front-end terminator).
- Key rotation/management UI; the shared secret comes from the environment.
- Multi-tenant deploy queues or concurrency control beyond a per-domain lock.

## Decisions

**HMAC-SHA256 via OpenSSL `libcrypto`.** Link `crypto` (widely available) for `HMAC`,
`SHA256` and `CRYPTO_memcmp` (constant-time comparison) instead of vendoring a hash or shelling
out to `openssl`. Alternative rejected: shelling out (fragile, slow) and a hand-rolled SHA-256
(avoidable crypto code).

**Signature covers `timestamp.body`.** The client signs `"<timestamp>.<body>"` and sends
`X-Tenant-Signature` and `X-Tenant-Timestamp`. The host recomputes and compares in constant
time, and rejects timestamps more than 300 seconds from now. Alternative rejected: signing only
the body (allows unlimited replay).

**Staging directory + atomic directory exchange.** Extraction goes to
`output/.staging/<domain>-<timestamp>`; entry paths are rejected if they escape the staging
root. The site's `output/<domain>` is replaced with `renameat2(RENAME_EXCHANGE)`, so an existing
reader keeps the old directory. Fallback (no `renameat2`): `rename` the old directory aside,
`rename` staging into place, then delete the old copy. Serving path is unchanged.

**Per-domain in-process lock.** A map of domain → mutex serialises concurrent deploys of the
same domain; different domains deploy independently. The secret is read from `DEPLOY_SECRET`.

## Risks / Trade-offs

- [New `libcrypto` dependency] → optional at build time with a clear build error; the platform
  already targets Linux with OpenSSL available.
- [Clock skew rejects valid deploys] → 300s window is generous; configurable via env.
- [`renameat2` unavailable on some filesystems] → the rename-aside fallback preserves atomicity
  of the visible directory name.
- [Shared secret leakage] → read from the environment only; never logged.

## Migration Plan

1. Build with `libcrypto`; deploy the new binary.
2. Set `DEPLOY_SECRET` in the environment and switch `deploy.sh` to the signed CLI.
3. Rollback: unset/rotate the secret and run the old direct-copy deploy script; no schema change.

## Open Questions

None.
