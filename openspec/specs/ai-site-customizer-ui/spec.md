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
The agent SHALL apply changes to the rendered site and reflect them in the view.

#### Scenario: Apply change
- **WHEN** the agent processes an instruction
- **THEN** the rendered site view updates to show the applied changes

