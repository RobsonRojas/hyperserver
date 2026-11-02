## Context

The edge already serves a metrics endpoint with a cardinality test (`test_metrics_cardinality`). Growth and billing flows log to stdout only.

## Goals / Non-Goals

**Goals:**
- Failures of these flows are observable and alertable.

**Non-Goals:**
- A new monitoring stack.

## Decisions

### D1 — Bounded labels only
Outcome and result classes as labels; never account, site or event identifiers, to keep cardinality and privacy bounded.

### D2 — Shared-memory counters like the existing ones
The master thread and workers update the same metric block.

## Risks / Trade-offs

- [Metric block growth] → extend the cardinality test to cover the new series.

## Migration Plan

Additive. Rollback: revert.
