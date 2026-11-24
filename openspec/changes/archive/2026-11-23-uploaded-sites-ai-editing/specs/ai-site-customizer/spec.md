## MODIFIED Requirements

### Requirement: Free-Form Customization
The agent SHALL be permitted to modify the markup, styles and scripts of generated template sites and validated uploaded static sites freely in order to fulfill requests that go beyond structured data editing.

#### Scenario: Request beyond the data model
- **WHEN** the user requests a layout or behavior change not covered by the structured data model
- **THEN** the agent edits the relevant markup, styles or scripts to implement it

#### Scenario: Uploaded static file tree is targeted
- **WHEN** the user requests a change to an uploaded static site
- **THEN** the agent edits only existing allowed HTML, CSS or JavaScript files in that site's validated output directory

### Requirement: Re-render After Change
After applying a change, the agent SHALL publish the delivered static output and trigger re-rendering where template source data requires it.

#### Scenario: Pages updated after an edit
- **WHEN** the agent changes an item's data or a template site's code
- **THEN** the affected pages are re-rendered and the change is visible in the delivered HTML

#### Scenario: Uploaded files published after an edit
- **WHEN** the agent changes an uploaded HTML, CSS or JavaScript file
- **THEN** the validated files replace their previous published versions and the rendered site view refreshes without template re-rendering
