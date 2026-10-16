# site-data-model Specification

## Purpose
Defines the site configuration and catalog items embedded directly in the generated site's code, so the server can render pages from them and both users and the AI agent can edit them without a separate data service.
## Requirements
### Requirement: Site Configuration Embedded In Code
The system SHALL embed the site configuration - including the site title, header content, header color, menu entries and editable texts - directly in the generated site's code (HTML or JavaScript) rather than in an external data store.

#### Scenario: Configuration is part of the site code
- **WHEN** a generated site is inspected
- **THEN** its configuration values are present in the site's own generated code with no external file or service providing them

#### Scenario: Configuration drives the header
- **WHEN** a page is rendered
- **THEN** the header content and header color come from the embedded configuration

### Requirement: Catalog Items Embedded In Code
When a template has a catalog, the system SHALL embed the catalog items directly in the generated site's code, where each item has a unique identifier and a set of detail fields describing that item.

#### Scenario: Items present for catalog sites
- **WHEN** a site based on a template with a catalog is generated
- **THEN** the catalog items are embedded in the site's generated code

#### Scenario: No items for catalog-less sites
- **WHEN** a site based on a template without a catalog is generated
- **THEN** the site's generated code contains no catalog item data

### Requirement: Rendering From Embedded Data
The server-side renderer SHALL consume the embedded configuration and catalog items at generation time to produce the site's pages, so that changing the embedded data and re-rendering changes the delivered content.

#### Scenario: Data change is reflected after re-render
- **WHEN** a catalog item's price is changed in the site's embedded data and the site is re-rendered
- **THEN** the catalog page and that item's detail page display the updated price

### Requirement: Programmatically Editable Data
The embedded configuration and catalog items SHALL be expressed as a valid JavaScript object that the customization agent can read and rewrite in place.

#### Scenario: Machine-readable embedded data
- **WHEN** the customization agent rewrites the embedded data in the site's code
- **THEN** the code remains valid and the site renders the updated configuration and items after re-rendering

