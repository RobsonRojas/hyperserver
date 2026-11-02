## Context

In main.cpp the marketing branch precedes the host-based branch that resolves custom domains, and it does not look at the host.

## Goals / Non-Goals

**Goals:**
- Predictable routing per host.

**Non-Goals:**
- Changing which hosts count as platform hosts.

## Decisions

### D1 — Decide by host before path
Reuse the host classification already used for panel routing; marketing applies only to the platform classes. Unknown hosts keep their current 404.

## Risks / Trade-offs

- [A platform host missing from the list loses the pages] → test the three production hostnames.

## Migration Plan

Behaviour change; rollback by revert.
