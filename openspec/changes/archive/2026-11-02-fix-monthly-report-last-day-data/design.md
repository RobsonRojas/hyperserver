## Context

`summarize` reads `analytics_daily`; `rollup_once` writes completed days (`day < today`) and deletes raw events older than 48 hours.

## Goals / Non-Goals

**Goals:**
- Complete and non-duplicated figures.

**Non-Goals:**
- Changing analytics retention.

## Decisions

### D1 — Union with raw events for days not yet rolled up
For days of the month missing in `analytics_daily`, count from `analytics_events`. Days present in the daily table win, so nothing is double counted.

## Risks / Trade-offs

- [Raw events are deleted after 48 hours] → the union only matters inside that window, which is exactly the gap.

## Migration Plan

Query change only. Rollback: revert.
