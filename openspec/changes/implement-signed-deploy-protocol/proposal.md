## Why

The `ai-landing-engine` specification's "Atomic Deploy Protocol" requires the engine to upload
a signed tarball to an authenticated host webhook, and the code even contains
`verify_hmac`/`atomic_swap` stubs — but `verify_hmac` unconditionally returns `true`, the
`atomic_swap` body is commented out, and no webhook endpoint exists. A deploy path that is
supposed to be authenticated and atomic is therefore missing and unsafe to enable.

## What Changes

- Implement **HMAC-SHA256 signature verification** with a shared secret, a timestamp header and
  a replay window; reject missing, malformed, stale or invalid signatures with `401`.
- Implement the **deploy webhook endpoint** that safely extracts an uploaded release into a
  staging directory and **atomically replaces** the site's output directory, never serving a
  partial release.
- Replace the `atomic_swap` stub with a real atomic directory exchange (`renameat2` with
  `RENAME_EXCHANGE`, with a safe fallback), and **roll back** on any failure before the swap.
- Add an **engine deploy CLI** that builds the release tarball and posts it with a valid
  signature.
- Remove the `domain_routing_table`/`handle_sni` deploy-era stubs that are not used.

## Capabilities

### New Capabilities

(none)

### Modified Capabilities

- `ai-landing-engine`: the "Atomic Deploy Protocol" requirement gains concrete signature,
  timestamps/replay and atomic-swap scenarios.
- `edge-host`: adds a "Signed Deploy Webhook" requirement describing verification, safe
  extraction and atomic replacement.

## Impact

- `edge-host/src/main.cpp` (webhook route, real `verify_hmac`/`atomic_swap`, remove stubs),
  a new `deploy` helper module, `edge-host/CMakeLists.txt` (crypto dependency),
  `ai-landing-engine/deploy.py` (new CLI) and `ai-landing-engine/main.py` (signing).
- `deploy.sh` uses the signed path instead of copying files directly.
- Tests in `tests/test_platform_api.py` (valid/invalid/expired signature, atomic replace).
- New dependency: a SHA-256/HMAC implementation (see design).
