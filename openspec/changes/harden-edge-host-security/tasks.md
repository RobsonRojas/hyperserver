## 1. Data Model and Migrations

- [ ] 1.1 Add migration `008_add_password_salt.sql` adding `users.password_salt`
- [ ] 1.2 Add migration `009_add_session_expiry.sql` adding `sessions.expires_at`
- [ ] 1.3 Extend `models.h` (`User.password_salt`, `Session.expires_at` + `token_hash`) and the `init_db()` schema in `main.cpp`

## 2. Path Confinement

- [ ] 2.1 Add a `safe_join(root, rel)` helper in `api.h` that canonicalizes and rejects paths escaping the root
- [ ] 2.2 Use the helper for `/admin/*`, `/site/<domain>/*` and Host-based static delivery in `main.cpp`
- [ ] 2.3 Change `serve_static_file` so a rejected path returns `404` with no body

## 3. Password Storage

- [ ] 3.1 Add CSPRNG salt generation in `api.h`
- [ ] 3.2 Update `hash_password`/`verify_password` in `auth.h` to take and store a per-account salt
- [ ] 3.3 Update registration and password-reset handlers to store a fresh salted hash
- [ ] 3.4 Transparently upgrade legacy (shared-salt) hashes on successful login

## 4. Session Hardening

- [ ] 4.1 Generate session tokens with `getrandom(2)` and store only the hashed token
- [ ] 4.2 Set `expires_at` on session creation and enforce it in `auth_user`
- [ ] 4.3 Purge expired sessions in `run_retention` alongside expired reset tokens
- [ ] 4.4 Keep logout deleting the session row

## 5. Abuse Protection

- [ ] 5.1 Add a per-worker token-bucket limiter keyed by client IP + operation
- [ ] 5.2 Apply it to registration, login, password recovery and reset; return `429` when exceeded
- [ ] 5.3 Make recovery replies uniform regardless of account existence
- [ ] 5.4 Make login failure replies uniform regardless of account existence

## 6. Reset Token Delivery

- [ ] 6.1 Stop returning the reset token in the API response
- [ ] 6.2 Log the token out-of-band (stderr) and echo it only when `EDGE_DEV_MODE=1`

## 7. Bounded Request Intake

- [ ] 7.1 Enforce a maximum header size and a maximum body size in the request reader
- [ ] 7.2 Apply `SO_RCVTIMEO` and return `408` on a stalled request
- [ ] 7.3 Return `413` when the body exceeds the configured maximum

## 8. Tests

- [ ] 8.1 Add tests for `/admin` and `/site` traversal returning `404`
- [ ] 8.2 Add a test that two accounts with the same password have different stored hashes
- [ ] 8.3 Add a test that the recovery response omits the token unless `EDGE_DEV_MODE=1`
- [ ] 8.4 Add a test that an exceeded login-attempt window returns `429`
- [ ] 8.5 Add a test that an expired session is rejected with `401`
- [ ] 8.6 Run the full `tests/test_platform_api.py` suite and `openspec validate --strict`
