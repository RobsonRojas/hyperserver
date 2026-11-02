## ADDED Requirements

### Requirement: Generated pages work at any mount point
The system SHALL generate pages whose references to the site's own stylesheet, script, images and other pages resolve correctly regardless of the URL prefix under which the site is served. A generated site SHALL render with its stylesheet and script applied when served at the root of a host, under `/site/<domain>/`, and under the live-preview prefix. References to external URLs, in-page anchors (`#...`) and non-HTTP schemes (`mailto:`, `tel:`) SHALL be left as written.

#### Scenario: Site served under the panel path prefix
- **WHEN** a generated `real-estate` site is requested at `/site/<domain>/index.html`
- **THEN** its stylesheet and script are requested under `/site/<domain>/` and are applied

#### Scenario: Site served at the root of a custom domain
- **WHEN** the same site is requested at `/index.html` on its own host
- **THEN** its stylesheet and script are requested under `/` and are applied

#### Scenario: Live preview
- **WHEN** an unsaved preview is opened under its preview prefix
- **THEN** the preview shows the template's styling

#### Scenario: Nested page
- **WHEN** a catalog item page at `imovel/<id>` is delivered
- **THEN** its stylesheet, script and link back to the catalog resolve to the site's own files

#### Scenario: External links and anchors are untouched
- **WHEN** a menu entry points to `https://example.com/` or `#contato`
- **THEN** the generated link keeps that value

### Requirement: Generated pages without a file extension are delivered as HTML
The system SHALL deliver a generated site page that has no file extension, such as a catalog item page, with `Content-Type: text/html` so the browser displays it.

#### Scenario: Item page is displayed
- **WHEN** a visitor requests `/site/<domain>/imovel/<id>`
- **THEN** the response has `Content-Type: text/html; charset=utf-8` and the browser renders the page

#### Scenario: Other extensionless files
- **WHEN** an extensionless file that is not a generated page is requested
- **THEN** the system keeps its existing content type

### Requirement: Referenced resources exist in the generated site
The system SHALL generate every site-local resource that a template's sample content references, so a site created from a template shows no broken images.

#### Scenario: Sample property images
- **WHEN** a site is created from the `real-estate` template with its sample items
- **THEN** each sample item's image is present in the generated site and is delivered with an image content type
