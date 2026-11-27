## Purpose

Oferecer um template de site com uma tela inicial de dois botões e um formulário do CRM diferente para cada botão, para fluxos de triagem simples.

## ADDED Requirements

### Requirement: Intake Template Has Two Screens
The platform SHALL offer a template named `triagem` that renders a home screen with exactly two buttons and one screen per button, each holding a different CRM form. The button labels, titles and texts SHALL be editable by the site owner.

#### Scenario: Home shows two buttons
- **WHEN** a visitor opens the home of a site created from the template
- **THEN** the page shows two buttons and no form

#### Scenario: Button opens its own form
- **WHEN** the visitor clicks the second button
- **THEN** the screen of the second form opens and the first form is not shown

#### Scenario: Works without JavaScript
- **WHEN** the visitor has JavaScript disabled and activates a button
- **THEN** the browser navigates to the page of that button's form

### Requirement: Each Button Is Bound To One CRM Form
Each button SHALL be bound to one published CRM form of the same site. A submission from a screen SHALL create a record only in the form bound to that screen.

#### Scenario: Records stay separated
- **WHEN** visitors submit both forms
- **THEN** each record is stored under the form of its own screen and the owner can filter by form

#### Scenario: Unbound button
- **WHEN** a button's form is unpublished or removed
- **THEN** the site does not render a broken screen and the owner sees a warning in the panel

### Requirement: Template Uses The Existing CRM Protections
Forms in the template SHALL keep the CRM consent text, signed token and honeypot, and SHALL render nothing when the CRM is off or the signing secret is missing.

#### Scenario: CRM off
- **WHEN** the CRM is disabled for the site
- **THEN** the form screens render without a form and the home buttons are hidden or marked unavailable
