## ADDED Requirements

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
