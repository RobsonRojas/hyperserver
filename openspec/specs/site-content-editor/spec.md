# site-content-editor Specification

## Purpose
Lets a site owner edit the structured content of a generated site from the dashboard — configuration, texts, menu and catalog items — with validation, preview, re-render and audit, without writing code or depending on the AI agent.
## Requirements
### Requirement: Structured Content Editing
The system SHALL let the owner of a site view and edit, through structured forms in the dashboard, the site's title, header text, header color, editable texts, menu entries and catalog items (including creating, editing, removing and reordering items). The system SHALL accept only values valid under the same data schema used by the customization agent, SHALL NOT offer free-form HTML/CSS/JavaScript editing through this editor, and SHALL restrict access to the site owner or an administrator.

#### Scenario: Owner edits the header
- **WHEN** the site owner changes the header text and color in the editor and saves
- **THEN** the new values are persisted in the site's structured data and the affected pages are re-rendered

#### Scenario: Owner manages catalog items
- **WHEN** the owner creates, edits, reorders or removes a catalog item
- **THEN** the site's item list reflects the change and the catalog and item pages are regenerated accordingly

#### Scenario: Non-owner cannot edit
- **WHEN** a user who does not own the site attempts to open or submit the editor
- **THEN** the system denies the operation with `403 Forbidden`

#### Scenario: Free-form code is not accepted
- **WHEN** a value containing markup or a script is submitted for a plain-text or color field
- **THEN** the system rejects it and does not persist it

### Requirement: Field-Level Validation and Error Reporting
The editor SHALL validate every submitted value on the server before persisting anything, SHALL report errors per field with an actionable message, and SHALL leave the site's data and rendered output unchanged when validation fails. Colors SHALL be normalized to a valid representation and URLs SHALL be sanitized to safe schemes.

#### Scenario: Invalid field blocks the whole save
- **WHEN** one field contains an invalid value and the others are valid
- **THEN** the response reports the offending field, nothing is persisted and the served site is unchanged

#### Scenario: Unsafe URL is rejected
- **WHEN** a menu entry uses a scheme other than a safe relative path, `http` or `https`
- **THEN** the system rejects the entry with a field error

#### Scenario: Valid color is normalized
- **WHEN** the owner submits a color in a supported notation
- **THEN** the system stores and applies its normalized value

### Requirement: Preview and Selective Re-render
The editor SHALL allow previewing the effect of a change before saving, and on save SHALL re-render only the pages affected by the change, reporting which pages were updated. If re-rendering fails, the previously served release SHALL remain intact.

#### Scenario: Preview does not publish
- **WHEN** the owner previews an unsaved change
- **THEN** the preview reflects the change and the public site is not modified

#### Scenario: Save re-renders affected pages only
- **WHEN** the owner saves a change to one catalog item
- **THEN** the catalog page and that item's page are regenerated and the report lists them

#### Scenario: Render failure preserves the release
- **WHEN** re-rendering fails after the data change
- **THEN** visitors continue to receive the previous release and the error is reported to the owner

### Requirement: Concurrent Edit Protection
The system SHALL version each site's editable content and SHALL reject a save based on an outdated version with `409 Conflict`, returning enough information for the client to reconcile, so that concurrent edits are never silently overwritten.

#### Scenario: Stale save is rejected
- **WHEN** two sessions load the same version and the second saves after the first
- **THEN** the second save is rejected with `409 Conflict` and the first change is preserved

#### Scenario: Reload allows a deliberate overwrite
- **WHEN** the owner reloads the current version after a conflict and submits again
- **THEN** the save is accepted and the new version is recorded

### Requirement: Content Change Audit Trail
The system SHALL record an audit entry for every accepted content change, containing the author, the affected site, the changed fields, the resulting version and the timestamp. The audit SHALL NOT duplicate free-text content that is not needed for traceability.

#### Scenario: Change is attributable
- **WHEN** a content change is accepted
- **THEN** an audit entry identifies who changed which fields, for which site and when

#### Scenario: Audit does not leak sensitive content
- **WHEN** the audit trail is inspected
- **THEN** it contains field identifiers and versions rather than full copies of private data

### Requirement: Editor Works Without the AI Agent
The content editor SHALL operate through the deterministic editing pipeline and SHALL remain fully functional when the AI agent is disabled, unconfigured or over budget.

#### Scenario: LLM disabled still allows editing
- **WHEN** the AI agent is disabled by configuration
- **THEN** the owner can still edit and save content through the dashboard editor

### Requirement: Editor Applies Only to Sites With Structured Content
The structured content editor SHALL apply only to sites whose page embeds the renderer's structured data. For a site that does not have it, such as one created by uploading static files, the system SHALL refuse the read and the write with a client error and a fixed explanatory message, and SHALL NOT report a server error.

#### Scenario: Reading an uploaded site's content
- **WHEN** the owner requests `GET /api/sites/<domain>/content` for a site created by upload
- **THEN** the system responds 409 with a message saying the site has no structured content and can be edited through its files or the AI
- **AND** the response is not a 500

#### Scenario: Writing an uploaded site's content
- **WHEN** the owner sends `PUT /api/sites/<domain>/content` for a site created by upload
- **THEN** the system responds 409 with the same message and leaves the site files unchanged

#### Scenario: Template sites are unaffected
- **WHEN** the owner requests the content of a site created from a template
- **THEN** the system responds 200 with the structured content, as before

#### Scenario: A genuine engine failure is still an error
- **WHEN** the engine fails for a reason other than a missing structured-data block
- **THEN** the system responds 500 with a generic message and does not expose internal details

### Requirement: Panel Offers Only the Edit Paths That Apply
The panel SHALL show "Editar conteúdo" only for sites that have structured content. For uploaded sites it SHALL show an AI editing entry instead, and the content editor route for such a site SHALL explain why the editor does not apply and link to the AI editing screen.

#### Scenario: Site list for an uploaded site
- **WHEN** the owner opens "Meus sites" with an uploaded site in the list
- **THEN** that row shows "Editar com IA" and no "Editar conteúdo" link

#### Scenario: Opening the editor route of an uploaded site directly
- **WHEN** the owner opens `#/editor/<domain>` for an uploaded site
- **THEN** the panel shows an explanation and a link to the site's AI editing screen, with no error banner
