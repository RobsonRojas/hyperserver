## MODIFIED Requirements

### Requirement: Static File Upload Option in Create Site Flow
The system SHALL provide an "Upload HTML" option in the site creation flow alongside template selection and migration, and an uploaded site SHALL become available to the AI customizer after successful creation.

#### Scenario: User selects upload option
- **WHEN** user opens the "Criar site" interface
- **THEN** an option to upload custom HTML files with optional CSS and JavaScript is displayed

#### Scenario: Uploaded site opens with AI customization
- **WHEN** an uploaded static site is successfully created
- **THEN** the site view and agent interface are available to its owner for subsequent natural-language edits
