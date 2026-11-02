# endpoint-rate-limits Specification

## Purpose
Protege a Stripe e o servidor de uso abusivo das rotas novas.
## Requirements
### Requirement: Provider-calling routes are rate limited
The system SHALL limit, per user, the requests that call the payment provider, answering 429 with a retry hint when the limit is exceeded.

#### Scenario: Checkout loop
- **WHEN** a user starts checkouts faster than the limit
- **THEN** further requests receive 429 and the provider is not called

#### Scenario: Normal use
- **WHEN** a user stays under the limit
- **THEN** requests are unaffected

### Requirement: Re-rendering routes are rate limited
The system SHALL limit, per user and site, the requests that re-render a site (tracking, share, SEO, report, gallery settings).

#### Scenario: Rapid saves
- **WHEN** settings are saved repeatedly in a short time
- **THEN** requests over the limit receive 429 and the site is rendered no more than the limit allows

