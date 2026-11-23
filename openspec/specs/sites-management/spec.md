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

### Requirement: AI Agent Ready
Opening a site (new or existing) SHALL present the AI agent interface ready to customize.

#### Scenario: Agent ready
- **WHEN** a site view is opened
- **THEN** the AI agent UI is visible and ready for input

### Requirement: Migrate Site From URL Option
The Create Site flow SHALL offer a "Migrar site" option, next to template selection, where the user enters the URL of an existing public site and an optional name, previews the mapping, and confirms the creation.

#### Scenario: Migrate option available
- **WHEN** user clicks "Create site"
- **THEN** the flow offers both template selection and "Migrar site"

#### Scenario: Migrate from URL
- **WHEN** user chooses "Migrar site", enters a URL, reviews the preview and confirms
- **THEN** the system creates the site from the mapped data and opens it with the AI agent ready for customization

