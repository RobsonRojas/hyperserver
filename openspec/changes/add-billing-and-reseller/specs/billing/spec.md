## Purpose

Turns the platform into a billable product: plans, subscriptions, payment collection through card and Pix, entitlement enforcement and a customer billing portal, with an auditable and idempotent financial trail.

## ADDED Requirements

### Requirement: Plan Catalog and Entitlements
The system SHALL maintain a versioned catalog of plans, each defining quantitative limits (at minimum sites, custom domains, monthly bandwidth, storage, AI customizations and lead forms) and feature flags. A subscription SHALL remain bound to the plan version it purchased. Administrators SHALL be able to publish a new plan version without changing existing subscriptions.

#### Scenario: Plan limits are visible before purchase
- **WHEN** a user views the available plans
- **THEN** the limits and features of each plan are shown unambiguously

#### Scenario: Existing subscription keeps its version
- **WHEN** an administrator publishes an updated plan with different limits
- **THEN** existing subscriptions keep the limits of the version they purchased

### Requirement: Subscription Lifecycle
The system SHALL manage a subscription through the states `trialing`, `active`, `past_due`, `suspended` and `canceled`, with effective dates and a grace period. Upgrades and downgrades SHALL take effect according to the billing cycle with proration, and cancellation SHALL keep access until the end of the paid period.

#### Scenario: Trial converts to active
- **WHEN** a trial subscription completes payment before it expires
- **THEN** the subscription becomes active with the purchased plan's entitlements

#### Scenario: Upgrade applies proration
- **WHEN** an active subscriber upgrades mid-cycle
- **THEN** the difference is prorated and the new entitlements apply immediately

#### Scenario: Cancellation keeps access until period end
- **WHEN** a subscriber cancels
- **THEN** the subscription remains usable until the end of the paid period and then becomes canceled

#### Scenario: Delinquency enters grace before suspension
- **WHEN** a renewal payment fails
- **THEN** the subscription becomes `past_due`, remains usable during the grace period, and only then moves to `suspended`

### Requirement: Card and Pix Payment Processing
The system SHALL collect payments through Stripe for cards and through a Pix-capable provider for instant bank payments, creating the charge server-side and never receiving or storing raw card data. Payment webhooks SHALL be authenticated, SHALL be idempotent by event identifier, and SHALL reconcile the subscription state even when events arrive out of order.

#### Scenario: Card payment is tokenized
- **WHEN** a subscriber pays by card
- **THEN** the payment is completed through the provider's hosted/tokenized flow and the platform stores no card number or security code

#### Scenario: Pix charge is confirmed asynchronously
- **WHEN** a subscriber pays a Pix charge and the provider confirms it
- **THEN** the subscription is activated and the payment is recorded exactly once

#### Scenario: Duplicate webhook is harmless
- **WHEN** the provider delivers the same payment event more than once
- **THEN** the system records and acts on it only once

#### Scenario: Out-of-order webhook converges
- **WHEN** a payment event arrives after a later subscription event
- **THEN** the final subscription state reflects the latest authoritative provider state

### Requirement: Entitlement Enforcement and Usage Metering
The system SHALL enforce plan entitlements on the server for every limited operation, SHALL meter usage per billing cycle, and SHALL warn before a limit is reached and block deterministically once a hard limit is exceeded. Enforcement SHALL NOT rely on the client interface. Usage SHALL reset at the start of each cycle and overage SHALL follow the plan's configured policy.

#### Scenario: Site limit blocks creation
- **WHEN** a subscriber at the plan's site limit attempts to create another site
- **THEN** the system rejects the creation with a clear limit error and does not create the site

#### Scenario: Warning precedes the hard limit
- **WHEN** usage crosses the plan's warning threshold
- **THEN** the owner is notified and the interface indicates the remaining allowance

#### Scenario: Usage resets with the cycle
- **WHEN** a new billing cycle starts
- **THEN** metered usage for the previous cycle is closed and the new cycle starts from zero

#### Scenario: Disabled feature is blocked
- **WHEN** an operation requires a feature not enabled in the subscriber's plan
- **THEN** the system rejects it with a clear entitlement error

### Requirement: Customer Billing Portal
The system SHALL provide an authenticated billing portal where the account owner can see the current plan, cycle usage, invoices and receipts, update the payment method, change plan and settle a past-due payment. The portal SHALL display at most the card brand and last four digits.

#### Scenario: Owner views invoices
- **WHEN** the account owner opens the billing portal
- **THEN** the invoices and receipts for the account are listed with their status and period

#### Scenario: Past-due payment is settled
- **WHEN** the account owner settles an overdue invoice in the portal
- **THEN** the subscription returns to active and the invoice is marked paid

#### Scenario: Non-owner cannot access billing
- **WHEN** a user who is not the account owner attempts to access billing
- **THEN** the system denies the operation

### Requirement: Financial Audit and Consistency
The system SHALL record every financial state change with its source (user action, provider webhook or administrator), a timestamp and a correlation identifier. Invoices SHALL be immutable once issued, and the system SHALL NOT create duplicate charges for the same period.

#### Scenario: State change is traceable
- **WHEN** a subscription changes state or a payment is recorded
- **THEN** an audit entry identifies the source, time and correlation identifier

#### Scenario: Duplicate charge is prevented
- **WHEN** the same billing period is processed more than once
- **THEN** the system keeps a single charge for that period
