## Purpose

Gives each user a screen to see and manage their own subscription, usage and invoices.

## ADDED Requirements

### Requirement: Subscription overview
The system SHALL show an authenticated user their current plan, subscription state, next charge date, cancellation status, usage against plan limits and invoice history, and SHALL never show another account's data.

#### Scenario: Subscribed user opens the screen
- **WHEN** a user with an active subscription opens "Minha assinatura"
- **THEN** the plan, state, next charge date, usage per limit and past invoices with receipt links are shown

#### Scenario: User without a paid plan
- **WHEN** a user on the legacy or free plan opens the screen
- **THEN** the available plans are shown with a button to subscribe

### Requirement: Self-service changes
The system SHALL let the user subscribe, change plan, update the payment method, cancel at the end of the paid period and undo that cancellation, with confirmation before cancelling.

#### Scenario: Change plan
- **WHEN** a subscribed user picks another plan and confirms
- **THEN** the subscription moves to that plan and the screen shows the new plan and limits

#### Scenario: Cancel at period end
- **WHEN** the user confirms cancellation
- **THEN** access continues until the end of the paid period and the screen shows the end date with an option to reactivate

#### Scenario: Update card
- **WHEN** the user chooses to update the payment method
- **THEN** they are sent to the hosted portal and return to the screen afterwards

### Requirement: Payment problem visibility
The system SHALL show a clear warning with a way to fix payment when the subscription is past due or suspended.

#### Scenario: Past due
- **WHEN** the subscription is past_due
- **THEN** the screen shows the problem, the grace deadline and a button to update the payment method
