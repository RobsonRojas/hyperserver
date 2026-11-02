## Context

`verify` is read-only with pass/warn/fail checks. `stripe_client.py` offers checkout, portal, get, update, cancel and credit commands.

## Goals / Non-Goals

**Goals:**
- Configuration errors are found at deploy time.

**Non-Goals:**
- Running provider tests in the default CI.

## Decisions

### D1 — A `check` command in the client
Read-only calls (retrieve each price, account balance) so `verify` stays read-only and needs no new dependency.

### D2 — Contract tests behind an environment variable
Skipped without `STRIPE_CONTRACT_KEY`, so the default suite stays offline.

## Risks / Trade-offs

- [Provider rate limits in verification] → one retrieve per price, at most a handful.

## Migration Plan

Additive.
