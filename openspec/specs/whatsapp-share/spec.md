# whatsapp-share Specification

## Purpose
Lets owners and visitors share a published site on WhatsApp with one tap, without third-party scripts.
## Requirements
### Requirement: Owner shares from the panel
The system SHALL offer the owner of a site a button that opens WhatsApp with an editable message containing the site address.

#### Scenario: Owner shares
- **WHEN** the owner clicks "Compartilhar no WhatsApp" on a published site
- **THEN** WhatsApp opens with the message and the site address properly encoded

### Requirement: Optional visitor share button
The system SHALL render a share button on the site only when the owner enabled it, as a plain link with no third-party script or tracking, and SHALL leave existing sites unchanged until enabled.

#### Scenario: Enabled
- **WHEN** the owner enables the option and the site is rendered
- **THEN** the pages contain a link that opens WhatsApp with the page address

#### Scenario: Default
- **WHEN** the owner never enabled the option
- **THEN** the rendered pages contain no share button

### Requirement: Referral link is explicit
The system SHALL include the owner's referral link in the panel message only when the referral program is active and the owner chose to include it.

#### Scenario: Owner includes referral
- **WHEN** the owner ticks the option to include the referral link
- **THEN** the message contains the link

### Requirement: Safe message
The system SHALL limit the message length and encode all special characters so the link always works.

#### Scenario: Special characters
- **WHEN** the message contains accents, spaces, `&` or `#`
- **THEN** the opened link preserves the text exactly

