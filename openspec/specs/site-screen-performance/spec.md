# site-screen-performance Specification

## Purpose
Torna a abertura da tela do site rápida e proporcional ao necessário.
## Requirements
### Requirement: Site settings are read without rendering
The system SHALL return a site's settings (tracking, sharing, report, gallery and the per-page SEO summary) in one request, and SHALL NOT render the site or start the engine when the site has not changed since the last read.

#### Scenario: Opening the site screen
- **WHEN** the owner opens a site that has not changed since the last time it was opened
- **THEN** one request returns all settings and no render or engine process runs

### Requirement: Stored copy stays consistent
The system SHALL treat the stored copy as valid only while the site is unchanged, so any publication (a setting, a content edit, an AI change) makes the next read refresh it, and SHALL fall back to the engine when the copy is missing.

#### Scenario: Save then read
- **WHEN** a setting is saved
- **THEN** the next read returns the new value

#### Scenario: Missing copy
- **WHEN** a site predates the stored copy
- **THEN** the first read fills it from the site data

