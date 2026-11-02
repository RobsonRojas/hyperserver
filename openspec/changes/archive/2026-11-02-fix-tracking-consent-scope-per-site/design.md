## Context

The loader reads and writes `ss_consent` in `localStorage`; with path-based serving all sites share one origin.

## Goals / Non-Goals

**Goals:**
- Choice scoped to the site.

**Non-Goals:**
- Server-side consent records.

## Decisions

### D1 — Key includes the site domain
The domain comes from a `data-site` attribute the engine already knows. Old key values are ignored, so visitors are asked once more instead of inheriting a choice made elsewhere.

## Risks / Trade-offs

- [Visitors asked again after the change] → acceptable, and the safer default.

## Migration Plan

Ship with the next render; `rerender-all` applies it to published sites.
