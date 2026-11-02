## Context

`rate_limit_allow(key, scale)` exists and is used by content-write, content-preview and generation; the routes added with Stripe and growth features do not use it.

## Goals / Non-Goals

**Goals:**
- Bounded provider calls and renders.

**Non-Goals:**
- Global quotas or billing-based limits.

## Decisions

### D1 — Reuse the existing bucket
Keys `billing:<user>` and `site-settings:<user>`, scales configurable like `CONTENT_PREVIEW_RATE_SCALE`.

## Risks / Trade-offs

- [Panel loads several settings at once] → read routes are not limited, only writes and provider calls.

## Migration Plan

Default limits chosen above normal panel use; rollback by raising the scale.
