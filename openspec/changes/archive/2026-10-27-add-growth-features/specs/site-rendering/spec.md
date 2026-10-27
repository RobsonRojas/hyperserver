## ADDED Requirements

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
