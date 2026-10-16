# site-templates Specification

## Purpose
Provides a catalog of ready-to-use static site templates for common business types, each with a consistent page structure (header, menu, content and, where relevant, a catalog with detail pages) that users can start from and that the server renders into static pages.
## Requirements
### Requirement: Base Template Catalog
The system SHALL provide a catalog of at least these base templates: `landing-page`, `real-estate`, and `salon`. Each template SHALL be identified by a unique kebab-case name and a short description.

#### Scenario: List available templates
- **WHEN** a user requests the available site templates
- **THEN** the system returns `landing-page`, `real-estate` and `salon`, each with its name and description

#### Scenario: Select a template for a new site
- **WHEN** a user selects the `real-estate` template for a new site
- **THEN** the system instantiates a site based on that template

### Requirement: Static Output From Templates
Each template SHALL be composed of HTML, CSS and JavaScript assets that the system renders on the server at generation time into static pages, and the delivered site SHALL NOT require server-side logic at request time.

#### Scenario: Instantiated site assets
- **WHEN** a template is instantiated for a domain
- **THEN** the resulting site contains an `index.html`, a stylesheet, an application script and, when the template has a catalog, additional generated HTML pages

### Requirement: Shared Layout Structure
Each template SHALL define a header and a navigation menu, and every generated page of the template SHALL include them.

#### Scenario: Header and menu on every page
- **WHEN** any page of an instantiated site is delivered
- **THEN** the page contains the site header and the navigation menu

### Requirement: Catalog and Detail Pages
The `real-estate` template SHALL produce a header, a menu and a catalog of properties, and SHALL produce a separate detail page for each item in the catalog, each reachable at its own URL.

#### Scenario: Open the catalog
- **WHEN** a visitor opens the `real-estate` site
- **THEN** a header, a navigation menu and a catalog listing of properties are displayed

#### Scenario: Open an item detail page
- **WHEN** a visitor follows the link to a property from the catalog
- **THEN** that property's own detail page is displayed at its individual URL

### Requirement: Non-Catalog Templates
Templates without a catalog SHALL still provide their own structured content section, and SHALL NOT be required to generate detail pages.

#### Scenario: Landing page template
- **WHEN** the `landing-page` template is rendered
- **THEN** it produces the header, the menu and its landing content sections without any property catalog pages

### Requirement: Template Selection in Create Flow
The system SHALL allow users to choose from available templates during site creation.

#### Scenario: Select template
- **WHEN** a user initiates "Create site"
- **THEN** the system presents the template catalog for selection

