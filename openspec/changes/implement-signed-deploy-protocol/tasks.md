## 1. Crypto and Build

- [ ] 1.1 Add `libcrypto` (OpenSSL) to `edge-host/CMakeLists.txt`
- [ ] 1.2 Add a `deploy.h` helper with HMAC-SHA256 sign and constant-time verify
- [ ] 1.3 Read the shared secret from `DEPLOY_SECRET` and the replay window from the environment

## 2. Webhook Endpoint

- [ ] 2.1 Add a deploy route handled before session auth that reads `X-Tenant-Signature` and `X-Tenant-Timestamp`
- [ ] 2.2 Reject missing, malformed or stale (outside window) signatures with `401`
- [ ] 2.3 Extract the archive into `output/.staging/<domain>-<timestamp>`, rejecting escaping entries
- [ ] 2.4 Replace `output/<domain>` atomically via `renameat2(RENAME_EXCHANGE)` with a rename-aside fallback
- [ ] 2.5 Serialise concurrent deploys per domain and roll back (delete staging) on failure
- [ ] 2.6 Remove the dead `domain_routing_table`/`handle_sni`/old stub bodies

## 3. Engine Deploy CLI

- [ ] 3.1 Add `ai-landing-engine/deploy.py` that packs a site into a tarball
- [ ] 3.2 Sign `timestamp.body` with `DEPLOY_SECRET` and POST it to the webhook
- [ ] 3.3 Update `ai-landing-engine/main.py` to use the shared signing helper
- [ ] 3.4 Update `deploy.sh` to publish via the signed CLI

## 4. Tests

- [ ] 4.1 Test a valid signed deploy replaces the site output
- [ ] 4.2 Test an invalid/missing signature returns `401` and leaves output unchanged
- [ ] 4.3 Test a stale timestamp returns `401`
- [ ] 4.4 Test an archive with a traversal entry is rejected and output is unchanged
- [ ] 4.5 Run `tests/test_platform_api.py` and `openspec validate --strict`
