## MODIFIED Requirements

### Requirement: Automated width verification
The project SHALL verify responsiveness automatically at the widths 320, 375, 414, 600, 768, 1024, 1280 and 1920 px and in landscape orientation on a phone (667x375 and 844x390 px), for representative pages of every template, every injected element, the CRM form of a site, and every screen of the management panel for both the owner and the administrator. The verification SHALL fail on horizontal overflow, a missing viewport declaration, touch targets under 44 px, body text under 14 px, fixed elements (badge, cookie notice, messaging button) that cover content or each other, images that lose their aspect ratio, and loss of function at 200% zoom. Each failure SHALL be reported with the page, width, element and measured value, and a written report SHALL be produced. A new panel screen or template SHALL be added to the verified list in the same change that introduces it.

#### Scenario: Regression
- **WHEN** a change makes a page overflow horizontally at 320 px
- **THEN** the verification fails and names the page and width

#### Scenario: Regression at a new width
- **WHEN** a change makes a page overflow horizontally at 414 px or in landscape
- **THEN** the verification fails and names the page, width and element

#### Scenario: Fixed element covers content
- **WHEN** the cookie notice or the messaging button hides a form control or a link at a narrow width
- **THEN** the verification fails and names the covered element

#### Scenario: Panel screen without coverage
- **WHEN** a panel route exists that is not in the verified list
- **THEN** the verification fails and names the route

#### Scenario: Report is produced
- **WHEN** the verification runs
- **THEN** it writes a report listing every page and width checked and every failure found
