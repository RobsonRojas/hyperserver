# site-tracking-integrations Specification

## Purpose
Lets a site owner connect Google Tag Manager and the Meta Pixel by entering only an identifier, loading them only after the visitor consents.
## Requirements
### Requirement: Identifier-only configuration
The system SHALL let the owner set a Google Tag Manager container ID and a Meta Pixel ID per site, SHALL validate their format, and SHALL generate the integration code itself without accepting owner-supplied HTML or scripts.

#### Scenario: Valid identifiers
- **WHEN** the owner saves `GTM-ABC1234` and a numeric Pixel ID
- **THEN** every page of the site includes the integration code for those identifiers

#### Scenario: Invalid identifier
- **WHEN** the owner enters an identifier in the wrong format or with markup
- **THEN** the system rejects it with the reason and changes nothing

#### Scenario: Nothing configured
- **WHEN** a site has no identifier
- **THEN** its pages contain no tracking code and no consent notice

### Requirement: Consent before tracking
The system SHALL NOT load Tag Manager or the Pixel before the visitor accepts, SHALL show an accessible notice in Portuguese while the choice is pending, and SHALL remember the choice in the visitor's browser.

#### Scenario: First visit
- **WHEN** a visitor opens a page of a site with tracking configured and has not chosen
- **THEN** the notice is shown and no request is made to the tracking providers

#### Scenario: Visitor accepts
- **WHEN** the visitor accepts
- **THEN** the integrations load immediately and on later visits without showing the notice

#### Scenario: Visitor declines
- **WHEN** the visitor declines
- **THEN** the integrations never load and the notice is not shown again

### Requirement: Basic events
The system SHALL, with consent, record a page view in the Pixel and SHALL signal a lead event to the Pixel and the Tag Manager data layer when the site's contact form is submitted successfully.

#### Scenario: Contact form sent
- **WHEN** a consenting visitor submits the contact form successfully
- **THEN** a lead event is signalled to the Pixel and the data layer

#### Scenario: No consent
- **WHEN** the visitor has not consented
- **THEN** no event is signalled

### Requirement: Owner control and safety
The system SHALL let the owner remove an identifier at any time, SHALL restrict changes to the site's owner, and SHALL be switchable off for the whole platform.

#### Scenario: Owner removes identifier
- **WHEN** the owner clears the Pixel ID
- **THEN** the next render of the site contains no Pixel code

#### Scenario: Another user
- **WHEN** a user who does not own the site tries to change its tracking settings
- **THEN** the system refuses and changes nothing

