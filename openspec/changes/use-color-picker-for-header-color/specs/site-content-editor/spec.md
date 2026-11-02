## MODIFIED Requirements

### Requirement: Structured Content Editing
The system SHALL let the owner of a site view and edit, through structured forms in the dashboard, the site's title, header text, header color, editable texts, menu entries and catalog items (including creating, editing, removing and reordering items). The header color SHALL be chosen with a color picker that shows the current color, and SHALL NOT require the owner to type a color code. The system SHALL accept only values valid under the same data schema used by the customization agent, SHALL NOT offer free-form HTML/CSS/JavaScript editing through this editor, and SHALL restrict access to the site owner or an administrator.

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

#### Scenario: Header color is picked, not typed
- **WHEN** the owner opens the editor
- **THEN** the header color is shown as a color picker set to the site's current color, and no text box is offered for typing a color code

#### Scenario: Picked color is saved
- **WHEN** the owner picks a color and saves
- **THEN** the site's header color is stored as that color and the pages are re-rendered with it

#### Scenario: Current color in short or named form
- **WHEN** the stored header color is a short code such as `#abc` or a color name
- **THEN** the picker shows that color, and the stored value changes only if the owner picks another color

#### Scenario: Selected color is readable
- **WHEN** a color is selected
- **THEN** its code is displayed next to the picker as read-only text
