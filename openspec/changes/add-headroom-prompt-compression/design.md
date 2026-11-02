## Context

`llm_adapter._user_content` joins the instruction and `json.dumps(inventory)`; `build_inventory` already omits bulk content (it lists file names, item ids and titles, menu and text keys). The system prompt (268 tokens) and tool specs (653 tokens) are identical on every call. A golden set of 124 instructions and an `--mode live` evaluation exist in `tests/run_eval.py`; production runs the system Python (3.14).

## Goals / Non-Goals

**Goals:**
- Fewer tokens for large catalogs.
- Zero change in behaviour when off, and zero loss of exactness when on.
- No new network egress and no new always-on service.

**Non-Goals:**
- Compressing the system prompt or the tool schemas (static, and the model needs them exactly).
- Changing what data the inventory contains (that is the privacy requirement of the customizer itself).
- Replacing the provider's prompt caching or the deterministic-first path.

## Decisions

### D1 — Library in process, not the Headroom proxy
`compress()` is called inside the engine so nothing new listens on a port, no second process needs supervision, and the data never leaves the process. *Alternative:* point the Anthropic base URL at `headroom proxy`; it needs no code, but it is another service to run and secure, it sees the whole request including the key, and it would also touch parts we want untouched.

### D2 — Compress the inventory only, above a threshold
The measured prompt is small and mostly static, so compression below roughly 800 inventory tokens costs latency for nothing. The threshold is `LLM_COMPRESSION_MIN_TOKENS` and the first task measures the real distribution before fixing the default.

### D3 — Verify, then fall back
The customizer is correct only with exact ids, hrefs, keys and file names. After compression the guard checks each one verbatim in the compressed text and otherwise sends the original. A bounded wall-clock limit (`LLM_COMPRESSION_TIMEOUT_MS`, default 300) protects latency.

### D4 — Isolated optional dependency
`requirements-headroom.txt` pins `headroom-ai==0.42.0`, base package only. The base package pulls `litellm`, `tiktoken` and `pydantic`, so it is installed on its own in the engine's environment only when the feature is wanted, imported lazily, and verified by the deployment check. `[ml]` and `[all]` bring PyTorch and are out of scope.

### D5 — Vendor signals off before import
The library enables an anonymous telemetry beacon and a daily update check by default. The module sets `HEADROOM_OFFLINE=1`, `HEADROOM_TELEMETRY=off`, `HEADROOM_BEACON=off`, `HEADROOM_UPDATE_CHECK=off` and `DO_NOT_TRACK=1` before importing, and a test fails if the import path can reach the network.

### D6 — Evaluation decides, not the vendor's numbers
The vendor reports 60-95% savings on JSON, measured on its own scenarios. Our payload is small and already compact, so the realistic gain is bounded by the inventory share, and the live evaluation on the 124-instruction set is the gate.

## Risks / Trade-offs

- [Compression changes an identifier] → exactness guard plus fallback, and a test with an adversarial inventory.
- [Savings are small for typical sites] → the threshold keeps small prompts untouched, and the measurement task may conclude that the right answer for small catalogs is to leave it off (the proposal accepts that outcome).
- [Heavy transitive dependencies on the server] → optional, isolated, version pinned, checked by `verify`, removable by deleting one requirements file.
- [Python 3.14 support of the dependency tree] → install and import on the production Python is an explicit task before any enablement.
- [A vendor release changes behaviour] → pinned version, upgrade only through the evaluation gate.

## Migration Plan

Additive and off by default. Rollout: measure, install on the server in the isolated environment, run the live evaluation with and without, enable `LLM_COMPRESSION=headroom` only if the gate passes. Rollback: set `LLM_COMPRESSION=off` (immediate) and optionally remove the package.
