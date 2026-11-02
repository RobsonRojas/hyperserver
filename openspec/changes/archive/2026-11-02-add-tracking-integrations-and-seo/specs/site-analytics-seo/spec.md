## MODIFIED Requirements

### Requirement: SEO Artifacts Generated With the Site
The system SHALL generate, as part of every render, a valid `sitemap.xml` listing the site's indexable pages and item pages under the canonical domain, a `robots.txt` that allows public pages and disallows administrative paths, and on every page a canonical link, a unique title, a meta description, Open Graph and Twitter Card metadata, the page language, and structured data appropriate to the template. A customized `robots.txt` supplied by the owner SHALL be preserved. The owner SHALL be able to override the title, description, sharing image and indexing of each page, falling back to values derived from the page content and then to the site defaults.

#### Scenario: Sitemap lists published pages
- **WHEN** a site with catalog items is rendered
- **THEN** `sitemap.xml` lists the home, catalog and item page canonical URLs

#### Scenario: Robots points to the sitemap
- **WHEN** a site is rendered
- **THEN** its `robots.txt` references the sitemap and disallows administrative paths

#### Scenario: Social metadata is present
- **WHEN** a page is shared on a social network
- **THEN** the page provides title, description and image metadata for the preview

#### Scenario: Custom robots is preserved
- **WHEN** the owner provides a custom `robots.txt`
- **THEN** a re-render keeps the custom file instead of overwriting it

#### Scenario: Sitemap contains no broken entries
- **WHEN** a page is removed from the site
- **THEN** the regenerated sitemap no longer lists it

#### Scenario: Every page has its own title and description
- **WHEN** a site with several pages and items is rendered
- **THEN** each page has a title that identifies the page and the site, and a description

#### Scenario: Per-page override
- **WHEN** the owner sets a title, description or image for a page
- **THEN** that page uses the owner's values in the title, description, Open Graph and Twitter Card tags, while other pages are unchanged

#### Scenario: Invalid override
- **WHEN** the owner enters a title or description over the limit or an image that is not an https address
- **THEN** the system rejects it with the reason and keeps the previous values

#### Scenario: Noindex page
- **WHEN** the owner marks a page as not to be indexed
- **THEN** the page carries a noindex directive and is left out of the sitemap
