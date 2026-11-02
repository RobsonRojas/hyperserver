# payments-readiness Specification

## Purpose
Detecta antes do primeiro cliente os erros de configuração da cobrança.
## Requirements
### Requirement: Deployment check validates payments configuration
The deployment verification SHALL, when payments are enabled, check the secret key format and mode, the webhook secret presence, that every configured price exists at the provider, and that the webhook endpoint is reachable, reporting each as pass, warning or failure.

#### Scenario: Wrong key mode
- **WHEN** a live key is configured next to test prices
- **THEN** the check fails and names the mismatch

#### Scenario: Missing price
- **WHEN** a configured price does not exist at the provider
- **THEN** the check fails and names the plan

#### Scenario: Disabled
- **WHEN** payments are disabled
- **THEN** the payment checks are skipped

### Requirement: Provider contract tests are available
The project SHALL provide an opt-in test suite that exercises checkout, portal, plan change and cancellation against the provider's test mode.

#### Scenario: Opt-in run
- **WHEN** the suite runs with a test-mode key
- **THEN** it covers the four flows and cleans up what it created

