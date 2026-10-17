## 1. Data Model and Migrations

- [x] 1.1 Add migration `008_add_password_salt.sql` adding `users.password_salt`
- [x] 1.2 Add migration `009_add_session_expiry.sql` adding `sessions.expires_at`
- [x] 1.3 Extend `models.h` (`User.password_salt`, `Session.expires_at` + `token_hash`) and the `init_db()` schema in `main.cpp`

## 2. Path Confinement

- [x] 2.1 Add a `safe_join(root, rel)` helper in `api.h` that canonicalizes and rejects paths escaping the root
- [x] 2.2 Use the helper for `/admin/*`, `/site/<domain>/*` and Host-based static delivery in `main.cpp`
- [x] 2.3 Change `serve_static_file` so a rejected path returns `404` with no body

## 3. Password Storage

- [x] 3.1 Add CSPRNG salt generation in `api.h`
- [x] 3.2 Update `hash_password`/`verify_password` in `auth.h` to take and store a per-account salt
- [x] 3.3 Update registration and password-reset handlers to store a fresh salted hash
- [x] 3.4 Transparently upgrade legacy (shared-salt) hashes on successful login

## 4. Session Hardening

- [x] 4.1 Generate session tokens with `getrandom(2)` and store only the hashed token
- [x] 4.2 Set `expires_at` on session creation and enforce it in `auth_user`
- [x] 4.3 Purge expired sessions in `run_retention` alongside expired reset tokens
- [x] 4.4 Keep logout deleting the session row

## 5. Abuse Protection

- [x] 5.1 Add a per-worker token-bucket limiter keyed by client IP + operation
- [x] 5.2 Apply it to registration, login, password recovery and reset; return `429` when exceeded
- [x] 5.3 Make recovery replies uniform regardless of account existence
- [x] 5.4 Make login failure replies uniform regardless of account existence

## 6. Reset Token Delivery

- [x] 6.1 Stop returning the reset token in the API response
- [x] 6.2 Log the token out-of-band (stderr) and echo it only when `EDGE_DEV_MODE=1`

## 7. Bounded Request Intake

- [x] 7.1 Enforce a maximum header size and a maximum body size in the request reader
- [x] 7.2 Apply `SO_RCVTIMEO` and return `408` on a stalled request
- [x] 7.3 Return `413` when the body exceeds the configured maximum

## 8. Tests

- [x] 8.1 Add tests for `/admin` and `/site` traversal returning `404`
- [x] 8.2 Add a test that two accounts with the same password have different stored hashes
- [x] 8.3 Add a test that the recovery response omits the token unless `EDGE_DEV_MODE=1`
- [x] 8.4 Add a test that an exceeded login-attempt window returns `429`
- [x] 8.5 Add a test that an expired session is rejected with `401`
- [x] 8.6 Run the full `tests/test_platform_api.py` suite and `openspec validate --strict`
