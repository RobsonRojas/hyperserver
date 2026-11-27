## Purpose

Dar ao dono do site uma tela web para gerenciar os registros do CRM e seus anexos, sem usar a API diretamente.

## ADDED Requirements

### Requirement: Owner Manages Records In The Panel
The panel SHALL provide a CRM screen where the owner lists the records of a site, filters them by form and status, and opens a record to see its fields and attachments.

#### Scenario: Filter by form and status
- **WHEN** the owner picks a form and the status `new`
- **THEN** the list shows only records of that form with that status

#### Scenario: Open a record
- **WHEN** the owner opens a record
- **THEN** the screen shows its answers and the list of attachments with name, type and size

### Requirement: Owner Updates Status And Notes
The owner SHALL be able to change a record's status and add or edit notes from the screen. Each change SHALL be saved through the existing audited operation.

#### Scenario: Status change
- **WHEN** the owner marks a record as contacted
- **THEN** the new status persists after reloading and an audit entry exists

### Requirement: Owner Downloads Attachments And Exports
The screen SHALL offer a download action for each attachment and the CSV export of the filtered list.

#### Scenario: Download from the record
- **WHEN** the owner clicks an attachment
- **THEN** the file downloads as an attachment

### Requirement: The Screen Shows Only The Owner's Data
The screen SHALL load only sites the user owns. When the CRM is off for a site, the screen SHALL say so, SHALL state that the site no longer shows forms or receives contacts, and SHALL keep the records already received available to the owner, so the owner can still read, export and delete them.

#### Scenario: CRM disabled
- **WHEN** the CRM is off for the site
- **THEN** the screen explains it is off and the records already received stay listed

#### Scenario: Other owner's site
- **WHEN** a user opens the CRM screen of a site they do not own
- **THEN** no data of that site is shown

### Requirement: Triagem Forms Can Be Created From The Screen
For a site created from the `triagem` template, the screen SHALL show which of its two screens have no published form and SHALL offer one action that creates and publishes the missing forms, each bound to its screen. The action SHALL be unavailable while the CRM is off.

#### Scenario: Missing forms
- **WHEN** the owner opens the forms area of a triagem site with no forms
- **THEN** the screen lists the two screens without a form and offers the creation action

#### Scenario: Creation
- **WHEN** the owner uses the action
- **THEN** both forms exist, published, each on its own screen, and the site's buttons stop showing as unavailable

#### Scenario: Other templates
- **WHEN** the site was not created from the triagem template
- **THEN** the screen does not offer the action
