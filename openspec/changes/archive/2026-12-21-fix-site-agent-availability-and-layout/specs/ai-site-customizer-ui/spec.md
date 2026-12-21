## ADDED Requirements

### Requirement: Accurate Unavailability Reason
When the AI cannot help because the provider is unreachable or rejects the platform's credentials, the agent SHALL say so with a machine-readable code distinct from "AI disabled or without key", and the panel SHALL show a fixed message that does not expose provider details. The reason, without any credential, SHALL be recorded in the operator log.

#### Scenario: Provider rejects the credentials
- **WHEN** the deterministic interpreter does not understand an instruction and the provider answers 401 or 403
- **THEN** the response is `422` with `code: "llm_unavailable"` and a fixed message saying the AI is unavailable at the moment
- **AND** the panel does not claim that AI mode is off or has no key
- **AND** the operator log records the provider status without the key

#### Scenario: AI really disabled
- **WHEN** `LLM_ENABLED` is false or no key is configured
- **THEN** the panel tells the user that AI mode is off, as before

### Requirement: AI Health Check for Operators
The platform SHALL provide an operator command that checks the configured provider with a minimal request and reports success or the reason, without printing any credential.

#### Scenario: Invalid key
- **WHEN** the operator runs the check and the provider rejects the key
- **THEN** the command exits non-zero and prints the provider status
- **AND** the output contains no part of the key

### Requirement: Agent Area Beside the Site Preview
The panel SHALL place the agent area at the top of the site screen, beside the site preview, so it is visible without scrolling. On narrow screens the agent SHALL appear directly above the preview.

#### Scenario: Wide screen
- **WHEN** the owner opens a site on a wide screen
- **THEN** the agent area is in the first row, to the right of the preview, and the other site settings are below it

#### Scenario: Narrow screen
- **WHEN** the owner opens a site on a narrow screen
- **THEN** the agent area appears above the preview
