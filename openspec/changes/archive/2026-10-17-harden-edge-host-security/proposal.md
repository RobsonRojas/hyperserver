## Why

Reviewing the delivered platform against its specifications surfaced concrete security
weaknesses that are exploitable today. Most seriously, the static file handler builds a
filesystem path from the raw request path without confinement, so
`/admin/../edge-host/src/auth.h` returns a source file outside the intended root
(arbitrary file read). Passwords are hashed with a single hard-coded global salt, password
recovery tokens are returned in the HTTP response body, the auth endpoints have no abuse
protection, and sessions never expire. These must be corrected before the platform handles
real users.

## What Changes

- **Path confinement (BREAKING for any client relying on traversal, i.e. none):** every
  static file served for `/admin/*`, `/site/<domain>/*` and Host-based delivery is resolved
  and verified to stay inside its intended root (`admin-panel/`, `ai-landing-engine/output/`);
  requests that escape are rejected with `404`.
- **Per-user password salting:** each account stores its own random salt and the password
  hash is computed with that salt instead of one shared constant, so identical passwords no
  longer produce identical hashes.
- **Out-of-band password reset:** the recovery endpoint never returns the reset token in the
  response. A delivery abstraction is introduced; the token is only echoed when an explicit
  development flag is enabled.
- **Abuse protection:** login, registration and password-recovery endpoints are rate limited
  per client IP, and replies are uniform so accounts cannot be enumerated by response
  differences.
- **Session hardening:** session tokens are generated from a CSPRNG, stored hashed at rest,
  and carry an expiry that is enforced and periodically purged.
- **Request limits:** the acceptor enforces a maximum header size, a maximum body size and a
  read timeout so a slow or oversized request cannot tie up a worker.

## Capabilities

### New Capabilities

- `edge-request-guard`: Confinement of static file serving plus bounded, timed HTTP request
  intake.

### Modified Capabilities

- `user-auth`: password storage, session security, reset delivery and abuse protection
  requirements are strengthened.
- `edge-host`: the request-intake requirement gains explicit parameter and timeout bounds.

## Impact

- `edge-host/src/main.cpp` (request intake, static serving), `edge-host/src/api.h`
  (path jail, CSPRNG tokens), `edge-host/src/auth.h` (salted hashing),
  `edge-host/src/routes.h` (rate limiting, reset delivery, session expiry),
  `edge-host/src/models.h` + a new migration for `users.password_salt`/`users.password_hash`
  semantics and `sessions.expires_at`.
- Tests in `tests/test_platform_api.py` (new negative/security cases).
- No new external dependencies; uses the C library and the existing SQLite ORM.
- Existing sessions become invalid once hashed-token storage ships, so users re-authenticate.
