# sites-management Specification

## Purpose
Enables users to list, create, and open sites; create site flow includes template selection and opens rendered site with AI agent ready.
## Requirements
### Requirement: List User Sites
The system SHALL show authenticated users a list of their created sites.

#### Scenario: View sites
- **WHEN** user navigates to Sites
- **THEN** the system displays the list of sites belonging to that user

### Requirement: Open Site
Users SHALL be able to open a site from the list to see its rendered view.

#### Scenario: Open site
- **WHEN** user clicks on a site in the list
- **THEN** the system opens the rendered site view

### Requirement: Create Site Flow
The system SHALL provide a "Create site" flow allowing template selection.

#### Scenario: Create site
- **WHEN** user clicks "Create site" and selects a template
- **THEN** the system creates a site from that template and opens rendered view with AI agent ready for customization

### Requirement: AI Agent Ready
Opening a site (new or existing) SHALL present the AI agent interface ready to customize.

#### Scenario: Agent ready
- **WHEN** a site view is opened
- **THEN** the AI agent UI is visible and ready for input

