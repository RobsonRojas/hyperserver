## Context

`ops/check_traceability.py` diffs `openspec/specs` only; implemented changes live under `openspec/changes` until archived.

## Goals / Non-Goals

**Goals:**
- Specs equal behaviour.
- A gate that cannot be bypassed by not archiving.

**Non-Goals:**
- Rewriting existing specs.

## Decisions

### D1 — Archive in dependency order
Billing, then Stripe, then growth changes, then the rest; resolve each delta against the main spec at archive time.

### D2 — Gate on completed-but-unarchived
Parse `tasks.md` of each active change; fail the check when all boxes are ticked and the folder is still active for more than a week.

## Risks / Trade-offs

- [Archiving merges conflicting deltas] → archive one at a time and validate after each.

## Migration Plan

Documentation and tooling only.
