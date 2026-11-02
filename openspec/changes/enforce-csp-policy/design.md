## Context

`security_header_lines` builds the policy per response kind (panel, site, strict). The rollout notes are in `ops/PRODUCTION_PENDING.md`.

## Goals / Non-Goals

**Goals:**
- Measure, then enforce.

**Non-Goals:**
- Subresource integrity for third-party tags.

## Decisions

### D1 — Aggregate-only reports
Store counts, not URLs or user agents, to stay inside the privacy posture.

### D2 — Move inline pieces to files first
The engine already writes `tracking.js`; do the same for the small inline scripts and move styles to `base.css` classes, as the responsive change began.

## Risks / Trade-offs

- [Template inline styles] → report data tells which remain before enforcing.

## Migration Plan

Report-only first, enforcement after the window, revert by variable.
