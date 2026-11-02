# billing-growth-observability Specification

## Purpose
Torna visíveis as falhas dos fluxos de cobrança e crescimento.
## Requirements
### Requirement: Billing and growth flows expose metrics
The system SHALL expose counters and age gauges for webhook events by outcome, provider calls by outcome, report sends and failures, and pending or failed re-render items, without labels that identify users or sites.

#### Scenario: Webhook outcomes
- **WHEN** webhook events are received, duplicated and rejected
- **THEN** the counters per outcome increase accordingly

#### Scenario: Stuck work is visible
- **WHEN** an event stays unapplied
- **THEN** the oldest-pending-age gauge grows until it is applied

### Requirement: Stale flows are detectable
The system SHALL report the time of the last successful reconciliation and report pass, and the deployment check SHALL warn when they are older than their expected interval while the feature is enabled.

#### Scenario: Reconciliation stopped
- **WHEN** the daily reconciliation has not succeeded for more than two days with Stripe enabled
- **THEN** the deployment check warns

