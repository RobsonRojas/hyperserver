## ADDED Requirements

### Requirement: Migrate Site From URL Option
The Create Site flow SHALL offer a "Migrar site" option, next to template selection, where the user enters the URL of an existing public site and an optional name, previews the mapping, and confirms the creation.

#### Scenario: Migrate option available
- **WHEN** user clicks "Create site"
- **THEN** the flow offers both template selection and "Migrar site"

#### Scenario: Migrate from URL
- **WHEN** user chooses "Migrar site", enters a URL, reviews the preview and confirms
- **THEN** the system creates the site from the mapped data and opens it with the AI agent ready for customization
