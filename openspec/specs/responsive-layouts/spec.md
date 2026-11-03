# responsive-layouts Specification

## Purpose
Makes every generated site, public platform page and the management panel adapt to screens from small smartphones to wide desktops, from the source of the generated HTML and CSS.
## Requirements
### Requirement: Responsive by default in generated sites
Every page the system generates for a site SHALL declare a device-width viewport and SHALL adapt its layout to widths from 320 px upward without horizontal page scrolling, without requiring JavaScript, and independent of which template produced it.

#### Scenario: Narrow smartphone
- **WHEN** any page of a generated site is opened at 320 px wide
- **THEN** the page has no horizontal scrolling and its text and images fit the screen

#### Scenario: Wide desktop
- **WHEN** the same page is opened at 1280 px wide
- **THEN** content is laid out in the wider arrangement with a readable line length

#### Scenario: New template
- **WHEN** a new template is added
- **THEN** its pages inherit the shared responsive base and are covered by the same checks

### Requirement: Adaptive navigation and content blocks
The system SHALL present the site menu so it stays usable on small screens by keyboard, touch and screen reader, SHALL rearrange catalog cards, detail pages and contact forms to the available width, and SHALL keep images inside their container.

#### Scenario: Menu on a small screen
- **WHEN** a page is opened on a narrow screen
- **THEN** the menu is available through a control that expands and collapses it, operable without a script

#### Scenario: Catalog grid
- **WHEN** a catalog page is viewed at increasing widths
- **THEN** cards are shown in one column on narrow screens and in more columns as space allows

#### Scenario: Touch targets
- **WHEN** a visitor uses touch
- **THEN** menu items, buttons and form controls are at least 44 px high

### Requirement: Injected elements adapt
Elements the platform adds to sites (platform badge, consent notice, share button, contact form) and the platform's public pages SHALL adapt to small screens and SHALL NOT cover page content or cause horizontal scrolling.

#### Scenario: Consent notice on a phone
- **WHEN** the consent notice is shown on a narrow screen
- **THEN** its buttons are fully visible and reachable and the page content can still be reached by scrolling

### Requirement: Responsive management panel
The management panel SHALL be usable from 320 px to desktop widths: navigation SHALL collapse into an expandable menu, multi-column layouts SHALL stack, and wide tables SHALL scroll inside their own container rather than the page.

#### Scenario: Panel on a phone
- **WHEN** the panel is opened at 375 px wide
- **THEN** the navigation is reachable, screens do not scroll horizontally and the main actions can be tapped

#### Scenario: Wide table
- **WHEN** a table is wider than the screen
- **THEN** the table scrolls within its container and the rest of the page does not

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

