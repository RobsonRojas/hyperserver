# site-badge Specification

## Purpose
Shows a platform badge on generated sites of plans without badge removal, linking back with the owner's referral code.
## Requirements
### Requirement: Badge on eligible sites
The system SHALL render a "Feito com" badge in the footer of every page of a site whose plan does not include badge removal, and SHALL omit it for plans that include removal.

#### Scenario: Free plan site
- **WHEN** a site on a plan without badge removal is rendered
- **THEN** every HTML page contains the badge linking to the platform

#### Scenario: Paid plan with removal
- **WHEN** the owner's plan includes badge removal
- **THEN** the rendered pages contain no badge

### Requirement: Badge follows plan changes
The system SHALL re-render the site's pages when the owner's plan changes so that the badge matches the new plan.

#### Scenario: Upgrade
- **WHEN** the owner upgrades to a plan with badge removal
- **THEN** the badge disappears from the published site after re-render

### Requirement: Referral link and safe markup
The badge link SHALL carry the owner's referral code when the referral program is enabled, SHALL open without leaking the opener, and SHALL NOT break page layout or accessibility.

#### Scenario: Referral link
- **WHEN** a visitor follows the badge on a site whose owner has a referral code
- **THEN** the platform opens with that code attached

#### Scenario: Template without footer
- **WHEN** the template has no footer element
- **THEN** the badge is still present at the end of the page body

