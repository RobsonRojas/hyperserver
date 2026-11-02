## Purpose

Publishes indexable pages per business segment, practical guides and an opt-in gallery to attract small business owners through search.

## ADDED Requirements

### Requirement: Segment pages
The system SHALL publish a public page for each template segment in the catalog with a title, description, example and a call to create a site, and SHALL include them in a sitemap with canonical and Open Graph metadata.

#### Scenario: Visitor opens a segment page
- **WHEN** a visitor opens the page for a segment
- **THEN** it is served as HTML with canonical link, description and a visible call to create a site

#### Scenario: New segment in the catalog
- **WHEN** a segment is added to the catalog
- **THEN** its page and sitemap entry are generated

### Requirement: Practical guides
The system SHALL publish guides in Portuguese for business owners covering at least Google Meu Negócio, WhatsApp and Instagram, each linked from the segment pages.

#### Scenario: Guide available
- **WHEN** a visitor opens a guide
- **THEN** the guide is served with metadata and links back to site creation

### Requirement: Opt-in gallery
The system SHALL list a site in the public gallery only when its owner explicitly opted in, SHALL remove it when the owner revokes consent, and SHALL exclude unpublished or suspended sites.

#### Scenario: Owner opts in
- **WHEN** the owner enables the gallery option for a published site
- **THEN** the site appears in the gallery with a link

#### Scenario: Owner revokes
- **WHEN** the owner disables the option
- **THEN** the site no longer appears after the next gallery generation

#### Scenario: Suspended site
- **WHEN** a site is suspended
- **THEN** it is not shown in the gallery even if opted in
