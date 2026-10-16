## 1. Correct edge-host Requirements

- [x] 1.1 Rewrite "Process Isolation and Crash Recovery" to drop the unverified 2 ms respawn bound
- [x] 1.2 Rewrite "Dynamic SNI and TLS Certificates" to describe Host-header routing with TLS terminated by a front-end proxy and ACME out of scope
- [x] 1.3 Rewrite "Zero-Copy Static Serving" to describe `sendfile(2)` of the exact file with no pre-compressed negotiation
- [x] 1.4 Confirm each corrected requirement keeps at least one WHEN/THEN scenario

## 2. Correct Admin Specs

- [x] 2.1 Add a "Self-Service Accounts and Roles" requirement to `user-management`
- [x] 2.2 Add an "End-User Access to the Panel" requirement to `hosting-admin-panel`

## 3. Verify

- [x] 3.1 Run `openspec validate align-specs-with-delivered-behavior --strict`
- [x] 3.2 Confirm the corrected requirement headers match the main specs so the archive merge succeeds
- [x] 3.3 Confirm no source or test behavior is affected by this documentation-only change
