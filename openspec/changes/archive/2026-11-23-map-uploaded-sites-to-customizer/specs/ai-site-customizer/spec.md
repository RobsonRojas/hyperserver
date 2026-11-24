## MODIFIED Requirements

### Requirement: Natural-Language Customization
The agent SHALL accept natural-language instructions and route them through template or uploaded-static execution based on the site's persisted customization mapping.

#### Scenario: Uploaded static mapping is selected
- **WHEN** the site customization mapping is uploaded-static
- **THEN** the agent uses static-file inventory and mutation tools instead of template data tools

#### Scenario: Template mapping is selected
- **WHEN** the site customization mapping is template
- **THEN** the agent uses existing structured data and template re-rendering tools
