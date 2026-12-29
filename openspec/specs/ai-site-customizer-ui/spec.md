# ai-site-customizer-ui Specification

## Purpose
Provides UI for the AI site customizer to interact with the site being customized.
## Requirements
### Requirement: Agent Chat Interface
The system SHALL provide a chat/interface to send natural-language instructions to the AI agent for generated template sites and uploaded static sites.

#### Scenario: Send instruction
- **WHEN** user types an instruction
- **THEN** the system sends it to the agent and displays the result

#### Scenario: Uploaded site chat is available
- **WHEN** an owner opens an uploaded static site
- **THEN** the same agent chat interface is visible and can accept instructions

### Requirement: Apply Changes
The agent SHALL apply changes to the rendered site and reflect them in the view. When the agent cannot apply an instruction, the system SHALL answer with a JSON object carrying the real reason and a machine-readable code, SHALL NOT count the attempt against the plan's AI customization quota, and the panel SHALL show that reason to the user instead of a generic error.

#### Scenario: Apply change
- **WHEN** the agent processes an instruction
- **THEN** the rendered site view updates to show the applied changes

#### Scenario: Instruction not understood
- **WHEN** the agent cannot interpret an instruction
- **THEN** the response is `422` with an object containing `error` and `code: "not_understood"`, the quota is not consumed, and the panel shows the reason with examples of accepted instructions

#### Scenario: AI mode unavailable
- **WHEN** the LLM is disabled or has no key and the deterministic interpreter does not understand the instruction
- **THEN** the panel tells the user that AI mode is off, in addition to the reason

### Requirement: Accurate Unavailability Reason
When the AI cannot help because the provider is unreachable or rejects the platform's credentials, the agent SHALL say so with a machine-readable code distinct from "AI disabled or without key", and the panel SHALL show a fixed message that does not expose provider details. The reason, without any credential, SHALL be recorded in the operator log.

#### Scenario: Provider rejects the credentials
- **WHEN** the deterministic interpreter does not understand an instruction and the provider answers 401 or 403
- **THEN** the response is `422` with `code: "llm_unavailable"` and a fixed message saying the AI is unavailable at the moment
- **AND** the panel does not claim that AI mode is off or has no key
- **AND** the operator log records the provider status without the key

#### Scenario: AI really disabled
- **WHEN** `LLM_ENABLED` is false or no key is configured
- **THEN** the panel tells the user that AI mode is off, as before

### Requirement: AI Health Check for Operators
The platform SHALL provide an operator command that checks the configured provider with a minimal request and reports success or the reason, without printing any credential.

#### Scenario: Invalid key
- **WHEN** the operator runs the check and the provider rejects the key
- **THEN** the command exits non-zero and prints the provider status
- **AND** the output contains no part of the key

### Requirement: Agent Area Beside the Site Preview
The panel SHALL place the agent area at the top of the site screen, beside the site preview, so it is visible without scrolling. On narrow screens the agent SHALL appear directly above the preview.

#### Scenario: Wide screen
- **WHEN** the owner opens a site on a wide screen
- **THEN** the agent area is in the first row, to the right of the preview, and the other site settings are below it

#### Scenario: Narrow screen
- **WHEN** the owner opens a site on a narrow screen
- **THEN** the agent area appears above the preview

### Requirement: Histórico de alterações persistente
The system SHALL record every change the Agent applies to a site, every undo and every discarded preview, with its date, the owner who asked, the request text, the summary, the files touched, whether it came from the AI or from the simple interpreter, and the AI cost, and the site screen SHALL list the history, newest first, from the server, so that it is identical after a page reload or in another browser.

#### Scenario: O histórico sobrevive ao F5
- **WHEN** the owner applies a change and reloads the page
- **THEN** the history lists that change with its date, summary and files

#### Scenario: Desfazer fica registrado
- **WHEN** the owner undoes the last change
- **THEN** the history shows the undo as its own item and marks the undone change

#### Scenario: Histórico limitado ao dono do site
- **WHEN** a user who does not own the site asks for its history
- **THEN** the system refuses with 403 and returns no item

#### Scenario: Histórico removido com o site
- **WHEN** the site or the account is deleted
- **THEN** its history is deleted with it

### Requirement: Detalhes de cada item do histórico
Each history item SHALL have a button that shows its details: the request text, the summary and, per file, the passages before and after the change (bounded in size, with a note when cut), and an item without stored passages SHALL say so instead of showing an empty box.

#### Scenario: Ver o antes e o depois
- **WHEN** the owner opens the details of an item that changed `index.html`
- **THEN** the panel shows the file name and, for each changed passage, the text before and after

#### Scenario: Trecho cortado
- **WHEN** a passage is larger than the stored limit
- **THEN** the details show the start of it and say that it was cut

### Requirement: A alteração aplicada tem efeito visível ou o dono é avisado
Before an AI change is offered for confirmation, the engine SHALL check that a text it changed in an element with an `id` is not overwritten by a script of the page, SHALL send the model back to fix the script too (up to three reminders), and, if the change is still offered, the preview SHALL carry a warning that the panel shows next to the Apply button.

#### Scenario: Texto reescrito por script
- **WHEN** the AI changes the label of `<button id="sign">` in the HTML and a script sets `sign` text on load
- **THEN** the model is told which script line overwrites it and must change that line too before finishing

#### Scenario: Aviso quando o texto continua sobrescrito
- **WHEN** the model finishes while a script still overwrites the changed text
- **THEN** the preview lists a warning naming the element and the script line, and the panel shows it

#### Scenario: Texto sem script
- **WHEN** no script assigns the element
- **THEN** no warning is shown

### Requirement: Aplicar bloqueado com barra de progresso
While a request to the Agent is running (the instruction, the answer to a question and the confirmation), the Apply button, the answer options, the confirm and discard buttons and the instruction field SHALL be disabled, and the panel SHALL show a progress bar with the elapsed time, so a second click cannot start a second request.

#### Scenario: Segundo clique não envia outro pedido
- **WHEN** the owner clicks Apply and clicks again before the answer arrives
- **THEN** only one request reaches the server

#### Scenario: Barra visível e removida
- **WHEN** the request ends, with success or with an error
- **THEN** the bar disappears, the controls are enabled again and the owner's text stays in the field if it failed

