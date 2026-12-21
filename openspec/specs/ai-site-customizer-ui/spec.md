# ai-site-customizer-ui Specification

## Purpose
Provides UI for the AI site customizer to interact with the site being customized.
## Requirements
### Requirement: Agent Chat Interface
The system SHALL provide a chat/interface to send natural-language instructions to the AI agent for generated template sites and uploaded static sites.

#### Scenario: Send instruction
- **WHEN** user types an instruction
- **THEN** the system sends it to the agent and displays the result

#### Scenario: Uploaded site chat is available
- **WHEN** an owner opens an uploaded static site
- **THEN** the same agent chat interface is visible and can accept instructions

### Requirement: Apply Changes
The agent SHALL apply changes to the rendered site and reflect them in the view. When the agent cannot apply an instruction, the system SHALL answer with a JSON object carrying the real reason and a machine-readable code, SHALL NOT count the attempt against the plan's AI customization quota, and the panel SHALL show that reason to the user instead of a generic error.

#### Scenario: Apply change
- **WHEN** the agent processes an instruction
- **THEN** the rendered site view updates to show the applied changes

#### Scenario: Instruction not understood
- **WHEN** the agent cannot interpret an instruction
- **THEN** the response is `422` with an object containing `error` and `code: "not_understood"`, the quota is not consumed, and the panel shows the reason with examples of accepted instructions

#### Scenario: AI mode unavailable
- **WHEN** the LLM is disabled or has no key and the deterministic interpreter does not understand the instruction
- **THEN** the panel tells the user that AI mode is off, in addition to the reason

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
