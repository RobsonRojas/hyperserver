## 1. Crypto and Build

- [x] 1.1 Add `libcrypto` (OpenSSL) to `edge-host/CMakeLists.txt`
- [x] 1.2 Add a `deploy.h` helper with HMAC-SHA256 sign and constant-time verify
- [x] 1.3 Read the shared secret from `DEPLOY_SECRET` and the replay window from the environment

## 2. Webhook Endpoint

- [x] 2.1 Add a deploy route handled before session auth that reads `X-Tenant-Signature` and `X-Tenant-Timestamp`
- [x] 2.2 Reject missing, malformed or stale (outside window) signatures with `401`
- [x] 2.3 Extract the archive into `output/.staging/<domain>-<timestamp>`, rejecting escaping entries
- [x] 2.4 Replace `output/<domain>` atomically via `renameat2(RENAME_EXCHANGE)` with a rename-aside fallback
- [x] 2.5 Serialise concurrent deploys per domain and roll back (delete staging) on failure
- [x] 2.6 Remove the dead `domain_routing_table`/`handle_sni`/old stub bodies

## 3. Engine Deploy CLI

- [x] 3.1 Add `ai-landing-engine/deploy.py` that packs a site into a tarball
- [x] 3.2 Sign `timestamp.body` with `DEPLOY_SECRET` and POST it to the webhook
- [x] 3.3 Update `ai-landing-engine/main.py` to use the shared signing helper
- [x] 3.4 Update `deploy.sh` to publish via the signed CLI

## 4. Tests

- [x] 4.1 Test a valid signed deploy replaces the site output
- [x] 4.2 Test an invalid/missing signature returns `401` and leaves output unchanged
- [x] 4.3 Test a stale timestamp returns `401`
- [x] 4.4 Test an archive with a traversal entry is rejected and output is unchanged
- [x] 4.5 Run `tests/test_platform_api.py` and `openspec validate --strict`
