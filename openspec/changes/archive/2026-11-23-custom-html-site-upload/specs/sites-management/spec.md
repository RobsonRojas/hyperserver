## MODIFIED Requirements

### Requirement: Create Site Flow
The system SHALL provide a "Create site" flow allowing template selection, site migration from URL, or custom static HTML file upload. The flow
SHALL open from the "Criar site" action on the sites list, from the empty state of
the sites list, and from the address `#/sites/create`.

#### Scenario: Create site
- **WHEN** user clicks "Create site" and selects a template
- **THEN** the system creates a site from that template and opens rendered view with AI agent ready for customization

#### Scenario: Create site button opens the form
- **WHEN** the user is on "Meus sites" and clicks the "Criar site" button
- **THEN** the creation form opens showing options for template selection, URL migration, and HTML upload, and the sites list is no longer shown

#### Scenario: Empty state leads to the form
- **WHEN** the user has no sites and clicks "Criar site" in the empty-state message
- **THEN** the creation form opens

#### Scenario: Direct address opens the form
- **WHEN** the user opens the panel at `#/sites/create` while logged in
- **THEN** the creation form opens

#### Scenario: Legacy address still works
- **WHEN** the user opens the panel at `#/create` while logged in
- **THEN** the creation form opens
