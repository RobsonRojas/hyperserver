## Purpose

Collects subscription payments through Stripe and keeps local subscriptions consistent with Stripe, without card data ever reaching the platform.

## ADDED Requirements

### Requirement: Hosted checkout for subscribing
The system SHALL let an authenticated user start a subscription to a paid plan through a Stripe-hosted checkout created by the server, and SHALL NOT receive or store card data.

#### Scenario: User starts checkout
- **WHEN** an authenticated user requests a subscription to a paid plan that has a configured price
- **THEN** the system returns the URL of a hosted checkout for that plan and account

#### Scenario: Plan without a price
- **WHEN** the requested plan has no configured Stripe price
- **THEN** the system refuses with a clear error and creates no checkout

#### Scenario: Integration disabled
- **WHEN** the Stripe integration is not enabled
- **THEN** checkout requests are refused with 503 and existing plans and limits are unchanged

### Requirement: Authenticated and idempotent webhook
The system SHALL accept Stripe events only with a valid signature inside the tolerance window, SHALL record each event before processing, and SHALL apply each event identifier at most once.

#### Scenario: Invalid signature
- **WHEN** a webhook arrives with a missing, wrong or expired signature
- **THEN** it is rejected with 400 and nothing is recorded or changed

#### Scenario: Duplicate event
- **WHEN** an already-recorded event identifier is delivered again
- **THEN** the system answers 200 and changes nothing

#### Scenario: Payment completes
- **WHEN** a verified checkout-completed or subscription event arrives
- **THEN** the account's local subscription reflects the plan, state and period reported by Stripe

### Requirement: Convergence with Stripe
The system SHALL converge the local subscription to the state Stripe reports, regardless of event order, and SHALL reconcile periodically.

#### Scenario: Events out of order
- **WHEN** an older event is processed after a newer one
- **THEN** the final local state equals the current state in Stripe

#### Scenario: Missed webhook
- **WHEN** a webhook was never delivered and reconciliation runs
- **THEN** the local subscription is corrected to match Stripe

### Requirement: Failed payment handling
The system SHALL move an account to past_due when a renewal payment fails, restore it when payment succeeds, and notify the user by email.

#### Scenario: Renewal fails then succeeds
- **WHEN** a renewal fails and a later invoice is paid
- **THEN** the account goes to past_due and then back to active, and the user is notified of the failure
