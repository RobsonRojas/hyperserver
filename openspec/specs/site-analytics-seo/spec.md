# site-analytics-seo Specification

## Purpose
Gives each hosted site measurable visibility and search readiness: privacy-friendly aggregated analytics, and automatically generated SEO artifacts (sitemap, robots, canonical, social and structured metadata, Search Console verification).
## Requirements
### Requirement: Privacy-Friendly Aggregated Analytics
The system SHALL count page views per site without cookies, device storage or cross-site identifiers. Visitor identification for deduplication SHALL use a salted hash of the network address whose salt is rotated at least daily and cannot be reversed; the system SHALL store only aggregated counts by site, page, day, referrer class and device class, and SHALL exclude known bots.

#### Scenario: Page view is counted without cookies
- **WHEN** a visitor loads a generated page
- **THEN** the visit is counted in aggregate and no cookie or persistent identifier is set

#### Scenario: Daily salt rotation prevents long-term identification
- **WHEN** analytics data from different days is compared
- **THEN** visitor hashes cannot be linked across days because the salt changed

#### Scenario: Bots are excluded
- **WHEN** a request is identified as a known bot
- **THEN** it is not counted as a human page view

#### Scenario: No individual visitor profile exists
- **WHEN** the analytics store is inspected
- **THEN** it contains only aggregate counts and no per-visitor record

### Requirement: Analytics Dashboard and Export
The site owner SHALL see, for a selected period, visits, top pages, referrer classes and device split for their site, and SHALL be able to export the aggregated report. The dashboard SHALL NOT expose data from other sites.

#### Scenario: Owner reviews site traffic
- **WHEN** the owner opens the analytics report for a site and period
- **THEN** visits, top pages, referrers and device split are displayed for that site only

#### Scenario: Report is exportable
- **WHEN** the owner exports the analytics report
- **THEN** the aggregated data for the selected period is produced in a portable format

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

### Requirement: Search Console Verification
The system SHALL let the owner register a search-engine verification token for a site and SHALL serve the corresponding verification meta tag or file on that site, reporting the current verification status.

#### Scenario: Owner registers a verification token
- **WHEN** the owner saves a verification token for a site
- **THEN** the rendered site serves the matching verification artifact

#### Scenario: Verification state is visible
- **WHEN** the owner views the SEO settings
- **THEN** the configured verification method and its status are shown

