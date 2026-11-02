# referral-lifecycle Specification

## Purpose
Fecha o ciclo de vida da indicação: estorno, revisão e antifraude por cartão.
## Requirements
### Requirement: Refund reverses the reward
The system SHALL reverse the referrer's credit when the invoice that triggered the reward is refunded, exactly once, keeping the ledger append-only.

#### Scenario: Refund after reward
- **WHEN** a rewarded referral's invoice is refunded
- **THEN** a negative ledger entry offsets the credit and the referral shows as reversed

#### Scenario: Repeated event
- **WHEN** the refund event is delivered again
- **THEN** no second reversal is written

### Requirement: Administrators resolve flagged referrals
The system SHALL let an administrator approve or reject a referral in review, releasing the reward on approval when the invited account has paid, and SHALL record each decision in the audit log.

#### Scenario: Approve
- **WHEN** an administrator approves a flagged referral whose invited account already paid
- **THEN** the reward is granted once

#### Scenario: Reject
- **WHEN** an administrator rejects it
- **THEN** no reward is ever granted for it

### Requirement: Shared card is a fraud signal
The system SHALL flag a referral for review when the invited account pays with a card fingerprint already used by the referrer, using at most one provider call per paying account, ever, and keeping only a hash of the fingerprint.

#### Scenario: Same card
- **WHEN** the invited account's first payment uses the referrer's card
- **THEN** the referral moves to review and no reward is granted

