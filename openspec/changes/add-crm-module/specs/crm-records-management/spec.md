## ADDED Requirements

### Requirement: Owner Sees Only Own Sites
The system SHALL let an authenticated owner list and read CRM records only of the sites that user owns. Every request that names a site, form or record SHALL resolve the owner of that object on the server and compare it with the authenticated user, and SHALL NOT trust any identifier sent by the client for authorization. A request for an object the user cannot access SHALL receive the same `404 Not Found` as a request for an object that does not exist.

#### Scenario: Owner lists own records
- **WHEN** an owner lists records of a site they own
- **THEN** the response contains only that site's records

#### Scenario: Record of another owner
- **WHEN** an owner requests a record id that belongs to a site owned by someone else
- **THEN** the answer is `404 Not Found`, identical to the answer for a record that does not exist

#### Scenario: Cross-site listing is impossible
- **WHEN** an owner lists records without naming a site
- **THEN** the system returns only records of the sites that owner owns, grouped by site

### Requirement: Search, Filter and Pagination
The system SHALL list records with pagination (cursor or page, bounded page size), sorted by date, and SHALL support filtering by form, status, tag, date range and a consent flag, plus exact search by e-mail or phone and bounded free-text search. Filters SHALL be validated against an allow-list. Responses SHALL list only the fields the caller asked for, up to the form definition, and SHALL never contain the master key, data keys or blind index values.

#### Scenario: Filter by status and period
- **WHEN** an owner filters records by status `new` and a date range
- **THEN** only records matching both are returned

#### Scenario: Invalid filter
- **WHEN** a request uses an unknown filter name or an out-of-range page size
- **THEN** the system answers `400 Bad Request` and returns no records

#### Scenario: Page size is bounded
- **WHEN** a request asks for more records per page than the maximum
- **THEN** the page is limited to the maximum

### Requirement: Record Editing
The system SHALL let the owner edit the CRM-managed attributes of a record: status (new, contacted, qualified, won, lost, archived), tags and internal notes, and SHALL let an administrator edit those plus the field values of the record, validated against the current definition of the form. Edits SHALL re-encrypt the changed values and refresh the blind indexes. Concurrent edits SHALL be detected with a revision number and the older edit SHALL be rejected with `409 Conflict`.

#### Scenario: Owner updates status and notes
- **WHEN** an owner changes the status of a record and adds a note
- **THEN** the change is stored encrypted and recorded in the audit log

#### Scenario: Edit conflict
- **WHEN** two edits are sent from the same revision
- **THEN** the second is rejected with `409 Conflict`

#### Scenario: Owner cannot change submitted values
- **WHEN** an owner tries to change the submitted field values of a record
- **THEN** the system rejects the request

#### Scenario: Administrator corrects a value
- **WHEN** an administrator corrects a field value with data that satisfies the form definition
- **THEN** the value is re-encrypted, the blind index is refreshed and the edit is recorded

### Requirement: Record Deletion
The system SHALL delete a record permanently when the owner or an administrator requests it, SHALL support deleting several records of one site in a single request with a bounded size, and SHALL return the number of records deleted. Deleting SHALL remove the record, its blind indexes and its pending notices.

#### Scenario: Delete one record
- **WHEN** an owner deletes a record of their site
- **THEN** the record and its indexes are gone and the deletion is recorded

#### Scenario: Bulk delete is bounded
- **WHEN** a request lists more records than the bulk limit
- **THEN** the system rejects it and deletes nothing

#### Scenario: Owner cannot delete another owner's record
- **WHEN** an owner includes a record id of another owner in a bulk delete
- **THEN** that id is treated as not found, nothing of the other owner is deleted and the rest follows the all-or-nothing rule

### Requirement: Export
The system SHALL let the owner export the filtered records of a site as CSV, and the administrator export any site's records, with a cap on the number of rows, with cells that start with a formula character neutralized, and with every export recorded in the audit log together with the filter and the row count.

#### Scenario: Owner exports
- **WHEN** an owner exports the records of a site
- **THEN** a CSV with the matching records is produced and the export is recorded

#### Scenario: Formula injection is neutralized
- **WHEN** a record contains a value starting with `=`, `+`, `-` or `@`
- **THEN** the exported cell cannot be executed as a formula

### Requirement: Administrator Management
The system SHALL give administrators a CRM management area covering every site and owner, with a list of sites that have the CRM and counters, a list of records across all sites with search and filters (owner, site, form, status, tag, period), record view, edit, delete, bulk delete, export, key rotation, and access to the audit log. Records belong to the site, so when a site changes owner the new owner sees them without any copy. Administrator access SHALL require the administrator role verified on the server, and a non-administrator SHALL receive `404 Not Found` for these routes.

#### Scenario: Administrator searches all CRMs
- **WHEN** an administrator filters records by owner and period
- **THEN** records of all that owner's sites that match are returned

#### Scenario: Non-administrator is refused
- **WHEN** a user without the administrator role calls an administrator CRM route
- **THEN** the answer is `404 Not Found`

#### Scenario: Site changes owner
- **WHEN** a site is reassigned to another owner
- **THEN** the records stay in the site's database, the new owner sees them and the previous owner no longer does

### Requirement: Panel Screens
The panel SHALL provide, for the owner, a switch to enable the CRM on the site screen, a form builder that starts from the templates, a records screen with search, filters, detail, edit and delete, and CSV export; and, for the administrator, a CRM area with the cross-site list, search, filters, edit, delete and the audit log. The screens SHALL be responsive and accessible and SHALL show decrypted values only in the detail view that the user opened.

#### Scenario: Owner builds a form
- **WHEN** an owner chooses a template and customizes it in the panel
- **THEN** the form is saved and appears on the site after the next publish

#### Scenario: Administrator area is hidden from owners
- **WHEN** an owner opens the panel
- **THEN** the administrator CRM area is not shown
