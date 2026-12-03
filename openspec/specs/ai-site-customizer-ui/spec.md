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

