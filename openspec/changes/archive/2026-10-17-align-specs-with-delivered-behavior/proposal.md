## Why

Several synced requirements either describe behavior that was never delivered or no longer
describe the system: the edge host has no TLS/SNI handling or inline ACME issuance, static
serving always returns the exact requested file with no `Accept-Encoding` negotiation, the
"2 ms" worker-respawn bound is unverified, and the `user-management` / `hosting-admin-panel`
specs still describe only the legacy admin-only panel even though the platform now has
self-service accounts. Specifications that mis-describe the system make the test suite and
future work unreliable, so they must be corrected.

## What Changes

- **edge-host / Dynamic SNI and TLS Certificates**: restated to describe Host-header routing
  over HTTP with TLS terminated by a front-end proxy; inline ACME issuance is out of scope.
- **edge-host / Zero-Copy Static Serving**: restated to describe `sendfile(2)` of the exact
  requested file with an extension-derived `Content-Type`; automatic `.br`/`.gz` negotiation is
  removed from the contract.
- **edge-host / Process Isolation and Crash Recovery**: the unverified "less than 2 ms" respawn
  bound is replaced with a verifiable statement that a replacement worker is spawned.
- **user-management**: a requirement is added covering self-service accounts and the admin/user
  role model delivered by the platform.
- **hosting-admin-panel**: a requirement is added covering authenticated end-user access to the
  panel (dashboard, sites), which the current panel serves in addition to administrators.

This is a specification-correctness change: no runtime behavior changes. The AI-engine deploy
protocol is intentionally left untouched here; it is delivered by the companion
`implement-signed-deploy-protocol` change.

## Capabilities

### New Capabilities

(none)

### Modified Capabilities

- `edge-host`: SNI/TLS, static-serving and crash-recovery requirements are corrected to match
  delivered behavior.
- `user-management`: adds a requirement for self-service accounts and roles.
- `hosting-admin-panel`: adds a requirement for end-user access.

## Impact

- `openspec/specs/edge-host/spec.md`, `openspec/specs/user-management/spec.md` and
  `openspec/specs/hosting-admin-panel/spec.md` are updated when the change is archived.
- No source code changes. Future changes that implement TLS termination or compressed-asset
  negotiation would modify the edge-host requirements again.
