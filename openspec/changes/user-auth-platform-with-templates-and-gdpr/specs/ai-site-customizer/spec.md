## Purpose

Integrates the AI customizer with the site view and enforces ownership/permissions.

## MODIFIED Requirements

### Requirement: Ownership and Permissions
The system SHALL ensure only the site owner can customize their site.

#### Scenario: Owner customizes
- **WHEN** the site owner opens the rendered site with agent
- **THEN** the agent is enabled

#### Scenario: Non-owner cannot customize
- **WHEN** a non-owner attempts to access agent controls
- **THEN** the system denies or hides customization features
