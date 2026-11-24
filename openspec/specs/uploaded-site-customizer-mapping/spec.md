# uploaded-site-customizer-mapping Specification

## Purpose

Maps uploaded static site records to the AI customizer mode, allowed file inventory and static editing tools so uploaded HTML/CSS/JS sites can be customized reliably.

## Requirements

### Requirement: Uploaded Site Customizer Mapping
The system SHALL associate every successfully uploaded static site with an explicit uploaded-static customizer mode.

#### Scenario: Upload creates customization mapping
- **WHEN** a static upload is validated and published successfully
- **THEN** the resulting site record exposes an uploaded-static customization mode to the customizer

#### Scenario: Legacy uploaded site receives compatible mapping
- **WHEN** an existing uploaded site has no persisted customization mode
- **THEN** the system SHALL map it safely through existing uploaded-site metadata and make its static files available to the customizer

### Requirement: Static Customizer Inventory
The system SHALL build the AI customizer inventory from the uploaded site's allowed HTML, CSS and JavaScript files.

#### Scenario: Inventory includes static files
- **WHEN** the customizer opens an uploaded static site
- **THEN** the inventory lists existing `.html`, `.css` and `.js` files under the site's output directory

#### Scenario: Inventory excludes unsupported files
- **WHEN** an uploaded site directory contains unsupported or unrelated files
- **THEN** the customizer inventory SHALL NOT expose those files as editable targets

### Requirement: Explicit Customizer Routing
The system SHALL route customizer instructions according to the persisted customization mode rather than inferring behavior only from missing template data.

#### Scenario: Uploaded mode routes static tools
- **WHEN** an instruction is sent for a site mapped to uploaded-static mode
- **THEN** the customizer uses only static-file mutation tools and static validation

#### Scenario: Template mode remains unchanged
- **WHEN** an instruction is sent for a site mapped to template mode
- **THEN** the customizer continues using the structured template and re-rendering tools
