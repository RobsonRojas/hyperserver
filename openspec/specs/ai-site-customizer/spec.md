# ai-site-customizer Specification

## Purpose
Enables users to customize a generated site through natural-language commands that the AI agent turns into direct edits of the site's code and embedded data, removing the need for technical knowledge or full manual regeneration.
## Requirements
### Requirement: Natural-Language Customization
The agent SHALL accept user instructions in natural language and route them through template or uploaded-static execution based on the site's customization mapping. The corresponding customization SHALL be applied directly to the site's source files or re-rendering pipeline.

#### Scenario: Change header color by instruction
- **WHEN** the user requests that the header color be changed to a specific color
- **THEN** the agent edits the site's code so the header renders in the requested color

#### Scenario: Change a text by instruction
- **WHEN** the user asks to change a specific text of the site
- **THEN** the agent applies the new text to the relevant file

#### Scenario: Uploaded static mapping is selected
- **WHEN** the site's customization mapping is uploaded-static
- **THEN** the agent uses static-file inventory and mutation tools instead of template data tools

#### Scenario: Template mapping is selected
- **WHEN** the site's customization mapping is template
- **THEN** the agent uses existing structured data and template re-rendering tools

### Requirement: Data-Aware Editing
The agent SHALL be able to read and modify the configuration and catalog items embedded in the site's code, including editing an individual catalog item identified by the user.

#### Scenario: Edit a specific catalog item
- **WHEN** the user asks to change the data of one specific item in the catalog
- **THEN** the agent updates only that item's fields in the site's embedded data

### Requirement: Free-Form Customization
The agent SHALL be permitted to modify the markup, styles and scripts of generated template sites and validated uploaded static sites freely in order to fulfill requests that go beyond structured data editing.

#### Scenario: Request beyond the data model
- **WHEN** the user requests a layout or behavior change not covered by the structured data model
- **THEN** the agent edits the relevant markup, styles or scripts to implement it

#### Scenario: Uploaded static file tree is targeted
- **WHEN** the user requests a change to an uploaded static site
- **THEN** the agent edits only existing allowed HTML, CSS or JavaScript files in that site's validated output directory

### Requirement: Re-render After Change
After applying a change, the agent SHALL publish the delivered static output and trigger re-rendering where template source data requires it.

#### Scenario: Pages updated after an edit
- **WHEN** the agent changes an item's data or a template site's code
- **THEN** the affected pages are re-rendered and the change is visible in the delivered HTML

#### Scenario: Uploaded files published after an edit
- **WHEN** the agent changes an uploaded HTML, CSS or JavaScript file
- **THEN** the validated files replace their previous published versions and the rendered site view refreshes without template re-rendering

### Requirement: Change Scoping
The agent SHALL apply the requested change while preserving unrelated content and the site structure.

#### Scenario: Targeted change preserves the rest
- **WHEN** the user changes one text or one catalog item
- **THEN** the other texts, items and the overall structure of the site remain unchanged

### Requirement: Change Reporting
The agent SHALL report which files were modified and provide a summary of the applied change.

#### Scenario: Summary after customization
- **WHEN** the agent completes a customization
- **THEN** it reports the files it modified and a short summary of the change

### Requirement: Ownership and Permissions
The system SHALL ensure only the site owner can customize their site.

#### Scenario: Owner customizes
- **WHEN** the site owner opens the rendered site with agent
- **THEN** the agent is enabled

#### Scenario: Non-owner cannot customize
- **WHEN** a non-owner attempts to access agent controls
- **THEN** the system denies or hides customization features

### Requirement: Signature Endpoint in the Inventory
Para sites enviados com assinatura ativa, o inventário enviado à IA SHALL trazer o caminho do endereço de assinatura do site (`/api/esign/<domínio>/document`) e SHALL indicar se a página já o usa.

#### Scenario: Endpoint known to the AI
- **WHEN** a assinatura está ativa e a página tem `WEBHOOK_URL=""`
- **THEN** o inventário traz o caminho do endereço, para a IA apontar o `WEBHOOK_URL` para ele

### Requirement: Clear Answer About the Trigger Marker
Quando o pedido for fazer um botão "direcionar para a assinatura no provedor" e o botão já tiver `data-esign-trigger`, a IA SHALL explicar que o marcador só abre o formulário da plataforma e que o envio do documento da página depende do endereço de assinatura, em vez de responder que o botão já está configurado.

#### Scenario: Marker already there
- **WHEN** o botão já tem `data-esign-trigger` e a página envia o documento por `WEBHOOK_URL` vazio
- **THEN** a IA aponta o `WEBHOOK_URL` para o endereço de assinatura do site, ou explica o que falta, e nunca responde só que o atributo já existe
