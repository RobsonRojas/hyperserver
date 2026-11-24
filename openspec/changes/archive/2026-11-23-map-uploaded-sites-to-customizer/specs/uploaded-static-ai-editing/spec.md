## MODIFIED Requirements

### Requirement: Uploaded Static Site Customization
The system SHALL allow an authorized site owner to apply natural-language instructions to an uploaded static site identified by the explicit uploaded-static customization mapping.

#### Scenario: Owner edits uploaded HTML
- **WHEN** the owner instructs the agent to change text or markup in a mapped uploaded site
- **THEN** the agent modifies the relevant uploaded HTML file and preserves unrelated files and content

#### Scenario: Owner edits uploaded styles or scripts
- **WHEN** the owner instructs the agent to change a style or behavior supported by the mapped uploaded CSS or JavaScript
- **THEN** the agent updates the relevant validated file and reports the modified file
