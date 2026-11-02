# tracking-consent-scope Specification

## Purpose
Faz o consentimento valer apenas para o site em que foi dado.
## Requirements
### Requirement: Consent is per site
The system SHALL record a visitor's tracking choice separately for each site, so a choice made on one site does not apply to another served from the same origin.

#### Scenario: Two sites, one origin
- **WHEN** a visitor accepts on site A and then opens site B
- **THEN** site B asks again and loads nothing before the visitor accepts

#### Scenario: Decline stays local
- **WHEN** the visitor declines on site A
- **THEN** site B is not silenced

