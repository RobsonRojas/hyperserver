## Purpose

Lets users invite others with a personal link and rewards both sides once the invited user pays, with safeguards against abuse.

## ADDED Requirements

### Requirement: Personal referral link
The system SHALL give every user a unique referral code and link and SHALL attribute a newly registered account to the code present at sign-up.

#### Scenario: Sign-up through a link
- **WHEN** a visitor registers after opening a referral link
- **THEN** the new account is attributed to the referrer and the attribution cannot be changed later

#### Scenario: Unknown code
- **WHEN** the code does not exist
- **THEN** registration succeeds without attribution

### Requirement: Reward after first payment
The system SHALL grant the referrer a subscription credit and the invited user a first-period discount only after the invited user's first successful payment, exactly once per referral.

#### Scenario: Invited user pays
- **WHEN** the invited user's first invoice is paid
- **THEN** the referrer receives a credit, the discount is applied, and repeating the event grants nothing more

#### Scenario: Invited user never pays
- **WHEN** the invited user does not pay
- **THEN** no reward is granted

### Requirement: Abuse safeguards
The system SHALL flag self-referral by matching e-mail identity or a shared company e-mail domain (public providers excluded) and never reward it, SHALL cap rewards per referrer per month, and SHALL make credits non-redeemable for cash.

#### Scenario: Self-referral
- **WHEN** the invited account shares the e-mail identity or company domain of the referrer
- **THEN** no reward is granted and the case is flagged for review

#### Scenario: Monthly cap reached
- **WHEN** a referrer has reached the monthly cap
- **THEN** further referrals are recorded but earn nothing until the next month

### Requirement: Referral screen
The system SHALL show the user their link, invitations with status and credit balance, and SHALL let administrators list referrals and flagged cases.

#### Scenario: Referrer opens the screen
- **WHEN** a user opens "Indique e ganhe"
- **THEN** the link, each invitation's status and the credit balance are shown
