## MODIFIED Requirements

### Requirement: Base Template Catalog
The system SHALL provide a catalog of at least these base templates: `landing-page`, `real-estate`, and `salon`. Each template SHALL be identified by a unique kebab-case name and SHALL have a short description and a display title in Portuguese. The kebab-case name SHALL remain the identifier used to create sites, and the display title SHALL be used wherever the template is shown to a person.

#### Scenario: List available templates
- **WHEN** a user requests the available site templates
- **THEN** the system returns `landing-page`, `real-estate` and `salon`, each with its name, its Portuguese display title and its description

#### Scenario: Select a template for a new site
- **WHEN** a user selects the `real-estate` template for a new site
- **THEN** the system instantiates a site based on that template

#### Scenario: Templates are shown in Portuguese
- **WHEN** a user opens the "Create site" screen
- **THEN** each template is shown by its Portuguese title ("Página de apresentação", "Imobiliária", "Salão de beleza") and not by its kebab-case identifier

#### Scenario: Identifier unchanged
- **WHEN** a client creates a site with `template: "salon"`
- **THEN** the site is created from the salon template, exactly as before the titles existed

#### Scenario: Template without a title
- **WHEN** a catalog entry has no display title
- **THEN** the interface falls back to showing its identifier
