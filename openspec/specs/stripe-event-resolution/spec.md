# stripe-event-resolution Specification

## Purpose
Garante que eventos da Stripe nunca se percam por chegarem em ordem inesperada.
## Requirements
### Requirement: Resolve the account from any identifier in the event
The system SHALL resolve the account of a Stripe event from the Stripe subscription, the Stripe customer or the account identifier in the object metadata, in that order, and SHALL fetch the current subscription from Stripe when the event alone is not enough.

#### Scenario: Invoice before checkout
- **WHEN** an invoice-paid event arrives before the checkout-completed event of the same subscription
- **THEN** the invoice is recorded for the right account and the reward and commission hooks run once

#### Scenario: Update before creation
- **WHEN** a subscription-updated event arrives for a subscription not yet stored locally
- **THEN** the account is found through the metadata and the local subscription is created

### Requirement: Unresolved events stay pending
The system SHALL NOT mark an event as applied when its account could not be resolved, and SHALL retry pending events, answering the webhook with a retryable status.

#### Scenario: Unknown account
- **WHEN** an event arrives whose account cannot be resolved
- **THEN** it stays unapplied, the webhook answers a retryable status and a later delivery applies it

#### Scenario: Sweep
- **WHEN** events remain unapplied past a threshold
- **THEN** a periodic job reprocesses them and reports how many stay pending

