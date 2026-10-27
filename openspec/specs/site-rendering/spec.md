# site-rendering Specification

## Purpose
Renders a site's pages on the server at generation time into static HTML, including a dedicated page per catalog item, so sites are delivered as fast, indexable static files at their own URLs without server-side logic at request time.
## Requirements
### Requirement: Server-Side Rendering At Generation
The system SHALL render every page of a site on the server at generation time, producing final HTML that already contains the rendered content.

#### Scenario: Generate all pages
- **WHEN** a site with a catalog is generated
- **THEN** the server produces the home page, the catalog page and one page per catalog item

#### Scenario: Content present in delivered HTML
- **WHEN** a generated page is delivered
- **THEN** its content is present in the HTML without requiring client-side JavaScript to render it

### Requirement: Static Delivery Without Request-Time Logic
The generated pages SHALL be served as static files, and serving a request SHALL NOT execute site code on the server.

#### Scenario: Request served statically
- **WHEN** a visitor requests a generated page
- **THEN** the server returns the pre-rendered file without running any site-specific server logic

### Requirement: Per-Item Pages With Own URLs
When a site has a catalog, the system SHALL generate a distinct page for each catalog item, reachable at its own URL.

#### Scenario: Item URL resolves to its page
- **WHEN** a visitor requests the URL of a specific catalog item
- **THEN** the server returns that item's own rendered page

### Requirement: Shared Layout Rendered Server-Side
The renderer SHALL render the shared header and navigation menu into every page of the site.

#### Scenario: Consistent header and menu
- **WHEN** any page of a generated site is delivered
- **THEN** it contains the rendered header and navigation menu consistent with the embedded configuration

### Requirement: Re-render On Change
The system SHALL re-render the affected pages when the site's embedded configuration, items or code change, so the delivered static output stays consistent with its source.

#### Scenario: Affected pages refreshed
- **WHEN** an item's data changes and the site is re-rendered
- **THEN** every page that displays that item is regenerated with the updated data

### Requirement: SEO and Lead Capture Artifacts at Render
The system SHALL generate SEO artifacts (`sitemap.xml`, `robots.txt`, canonical, social and structured metadata) and the configured lead form as part of rendering a site, so that the delivered static output stays consistent with the site's configuration and items. When the site's pages, configuration or items change, the regenerated artifacts SHALL reflect the change.

#### Scenario: Render produces SEO artifacts
- **WHEN** a site is rendered
- **THEN** the output contains a sitemap, robots file and metadata consistent with its pages and canonical domain

#### Scenario: Removed page leaves the sitemap
- **WHEN** an item is removed and the site is re-rendered
- **THEN** the sitemap and navigation no longer reference the removed page

#### Scenario: Form follows configuration
- **WHEN** the lead form is enabled or disabled
- **THEN** the next render includes or omits the form accordingly

