## Context

`process_event` calls `account_for_stripe_subscription`; when it returns 0 the function returns true and the caller marks the event applied (see stripe.h). Stripe documents that event order is not guaranteed.

## Goals / Non-Goals

**Goals:**
- Order-independent processing.
- No silent loss.

**Non-Goals:**
- Replaying the Stripe event history in bulk.

## Decisions

### D1 — Resolve by customer and metadata
Checkout puts `account_id` in the subscription metadata already; read it from the fetched subscription. Store `provider_customer_id` on first sight so later events match by customer.

### D2 — Pending, not applied
Return 503 so Stripe retries with backoff, and let the daily reconciliation also sweep `billing_events` with empty `applied_at` older than an hour.

## Risks / Trade-offs

- [A permanently unresolvable event retries for days] → cap the sweep at 5 attempts and surface it in the admin events list.

## Migration Plan

Behaviour change only; no schema change besides an attempts counter on `billing_events`. Rollback: revert.
