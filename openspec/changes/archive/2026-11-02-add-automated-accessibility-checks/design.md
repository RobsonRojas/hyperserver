## Context

`tests/browser/responsive_check.mjs` already opens the representative pages at four widths through Chrome DevTools.

## Goals / Non-Goals

**Goals:**
- Catch missing labels, contrast and focus problems.

**Non-Goals:**
- Full WCAG conformance certification.

## Decisions

### D1 — axe-core vendored in the test tree
Pinned file loaded with `Runtime.evaluate`; no network at test time.

### D2 — Same page list as the width test
One list drives both checks so new templates are covered together.

## Risks / Trade-offs

- [Contrast findings on owner-chosen header colors] → audit the default colors and warn in the editor for low-contrast choices instead of failing.

## Migration Plan

Introduce as non-blocking for one release, then block.
