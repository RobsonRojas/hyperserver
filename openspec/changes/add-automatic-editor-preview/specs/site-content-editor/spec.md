## MODIFIED Requirements

### Requirement: Preview and Selective Re-render
The editor SHALL show the effect of a change before saving, and SHALL refresh that preview automatically while the owner edits, without requiring any button to be pressed. When the editor opens, it SHALL display the site as currently published. On save the editor SHALL re-render only the pages affected by the change, reporting which pages were updated. If re-rendering fails, the previously served release SHALL remain intact. Automatic previews SHALL NOT count against the limit that protects saving content.

#### Scenario: Preview does not publish
- **WHEN** the owner previews an unsaved change
- **THEN** the preview reflects the change and the public site is not modified

#### Scenario: Save re-renders affected pages only
- **WHEN** the owner saves a change to one catalog item
- **THEN** the catalog page and that item's page are regenerated and the report lists them

#### Scenario: Render failure preserves the release
- **WHEN** re-rendering fails after the data change
- **THEN** visitors continue to receive the previous release and the error is reported to the owner

#### Scenario: Preview follows the edit
- **WHEN** the owner changes a field and stops editing for a short moment
- **THEN** the preview refreshes on its own and shows the change, with no click

#### Scenario: Site shown when the editor opens
- **WHEN** the owner opens the editor before changing anything
- **THEN** the preview shows the site as currently published

#### Scenario: Rapid edits are coalesced
- **WHEN** the owner keeps typing across several fields
- **THEN** the system does not start a preview for each keystroke, and at most one preview is in progress at a time, ending with a preview of the latest content

#### Scenario: Invalid content while typing
- **WHEN** an automatic preview is rejected because a field is still invalid
- **THEN** the field errors are shown, the last valid preview stays visible, and the keyboard focus does not move

#### Scenario: Automatic previews do not block saving
- **WHEN** many automatic previews have run in a short period
- **THEN** the owner can still save the content

#### Scenario: Preview state is visible
- **WHEN** a preview is being generated, is current, or failed to refresh
- **THEN** the editor shows which of these states applies
