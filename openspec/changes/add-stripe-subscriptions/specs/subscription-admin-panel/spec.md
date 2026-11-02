## Purpose

Lets administrators see all users and their subscriptions and act on them, with an audit trail.

## ADDED Requirements

### Requirement: Administrator-only access
The system SHALL restrict the subscription management API and screen to administrators.

#### Scenario: Standard user
- **WHEN** a non-administrator calls an admin subscription route
- **THEN** the system answers 403 and returns no data

### Requirement: User and subscription listing
The system SHALL list users with plan, subscription state, period end and last payment status, paginated, searchable by name or email and filterable by state.

#### Scenario: Find past-due accounts
- **WHEN** the administrator filters by past_due
- **THEN** only users in that state are listed, with the days past due

### Requirement: Subscription detail and actions
The system SHALL show a user's invoices and billing events and SHALL let the administrator grant or change a plan for accounts without a Stripe subscription, cancel a subscription, and force a synchronization with Stripe. Every action SHALL be recorded in the audit log with the administrator, target and time.

#### Scenario: Cancel a subscription
- **WHEN** the administrator confirms cancelling a user's subscription
- **THEN** the subscription is cancelled, the user is notified and an audit entry is written

#### Scenario: Force synchronization
- **WHEN** the administrator requests synchronization for an account
- **THEN** the local state is refreshed from Stripe and the result is shown

#### Scenario: Manual plan on a Stripe subscription
- **WHEN** the administrator tries to set a plan manually on an account that has a Stripe subscription
- **THEN** the system refuses and explains that the change must be made through Stripe
