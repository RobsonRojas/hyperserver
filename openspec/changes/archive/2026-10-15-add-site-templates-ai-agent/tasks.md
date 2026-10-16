## 1. Template Catalog Scaffold

- [x] 1.1 Create the `ai-landing-engine/templates/` directory with one subdirectory per base template: `landing-page`, `real-estate`, `salon`
- [x] 1.2 Define a catalog manifest listing each template's name, description, whether it has a catalog and its render entry point
- [x] 1.3 Add a scaffold/instantiate routine that copies a selected template into a site output directory and binds the target domain
- [x] 1.4 Verify an instantiated template produces `index.html`, `style.css`, `app.js` and, for catalog templates, generated item pages

## 2. Site Data Model (Embedded In Code)

- [x] 2.1 Define the embedded data contract: a JavaScript object holding a `site` configuration section and an `items` section
- [x] 2.2 Ensure the configuration (title, header content, header color, menu entries, editable texts) is embedded inline in the generated site code
- [x] 2.3 Ensure catalog items, each with a unique `id` and detail fields, are embedded inline in the generated site code when the template has a catalog
- [x] 2.4 Omit the `items` section for templates without a catalog
- [x] 2.5 Confirm no external data file or service provides this data

## 3. Server-Side Renderer

- [x] 3.1 Implement a renderer that produces final HTML server-side from a template plus its embedded data
- [x] 3.2 Render the shared header and navigation menu into every page from the embedded configuration
- [x] 3.3 Render the home page and, for catalog templates, the catalog page
- [x] 3.4 Render one dedicated page per catalog item at its own URL (e.g. `/imovel/<id>`)
- [x] 3.5 Ensure delivered pages contain their content without client-side rendering and require no request-time server logic
- [x] 3.6 Add a re-render routine that regenerates only the pages affected by a change

## 4. Landing Page Template

- [x] 4.1 Build the `landing-page` template markup with header, menu and landing content sections rendered from embedded data
- [x] 4.2 Style the template so the header color and texts come from the embedded configuration
- [x] 4.3 Verify the rendered page contains the header, menu and landing sections in the HTML

## 5. Real Estate Template (Catalog + Detail)

- [x] 5.1 Build the `real-estate` template markup with header, menu and a catalog listing rendered server-side
- [x] 5.2 Embed sample property items (title, price, address, image, description) in the site code
- [x] 5.3 Render a catalog page listing the properties with links to each item's page
- [x] 5.4 Render one detail page per property at its own URL
- [x] 5.5 Verify each item link resolves to its own page and that editing item data plus re-rendering updates both the catalog and the detail page

## 6. Salon Template

- [x] 6.1 Build the `salon` template markup with header, menu and service/content sections rendered from embedded data
- [x] 6.2 Embed sample salon configuration and texts in the site code
- [x] 6.3 Verify the rendered `salon` pages contain the header, menu and content from the embedded data

## 7. AI Site Customizer

- [x] 7.1 Add a customization entry point that accepts a site directory and a natural-language instruction
- [x] 7.2 Give the agent read/write access to the site's files and instruct it to apply scoped edits
- [x] 7.3 Implement structured editing of the embedded data for configuration fields and single-item updates
- [x] 7.4 Allow free-form edits to markup, styles and scripts for requests beyond the data model
- [x] 7.5 Trigger a re-render of the affected pages after each change so the static output reflects it
- [x] 7.6 Validate the embedded data parses and conforms to the expected shape after each edit, with rollback on failure
- [x] 7.7 Emit a report of modified files and a summary of the applied change

## 8. Verification

- [x] 8.1 Add a test that changes the header color via the agent, re-renders, and asserts the delivered header reflects it
- [x] 8.2 Add a test that edits one catalog item via the agent and asserts only that item and its page changed
- [x] 8.3 Add a test that asserts each catalog item has its own generated page at its own URL
- [x] 8.4 Add a test that asserts delivered HTML contains content without executing client-side JavaScript
- [x] 8.5 Add a test that applies a free-form code customization and asserts unrelated content is preserved
- [x] 8.6 Run an end-to-end check: instantiate a template from the catalog, customize it, re-render and serve the result
