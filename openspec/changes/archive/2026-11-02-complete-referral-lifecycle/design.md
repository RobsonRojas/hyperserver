## Context

`credits` is an append-only ledger; `referrals.status` has pending, rewarded, review and capped. The refund event is not handled yet.

## Goals / Non-Goals

**Goals:**
- No reward survives a refund.
- No case stuck in review.

**Non-Goals:**
- Cash payouts.

## Decisions

### D1 — Reversal as a ledger entry
Insert a negative credit tied to the same `referral_id` with a unique constraint on (referral_id, reason) so repeats are ignored.

### D2 — Fingerprint from the paid charge
The invoice event carries only a charge id, so the first paid invoice of each account triggers one charge lookup for `payment_method_details.card.fingerprint`; only its SHA-256 is stored in `account_cards`. Never more than one provider call per paying account.

## Risks / Trade-offs

- [Negative balances] → balance is floored at zero for display; the ledger keeps the truth.

## Migration Plan

Additive column for the card hash and a unique index; rollback by revert.
