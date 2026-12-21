# uploaded-static-ai-editing Specification

## Purpose

Permite que proprietários customizem por linguagem natural sites estáticos criados a partir de arquivos HTML, CSS e JavaScript enviados, sem exigir edição manual ou conversão para templates.

## Requirements

### Requirement: Uploaded Static Site Customization
The system SHALL allow an authorized site owner to apply natural-language instructions to a static site identified by the explicit uploaded-static customization mapping.

#### Scenario: Owner edits uploaded HTML
- **WHEN** the owner instructs the agent to change text or markup in an uploaded site
- **THEN** the agent modifies the relevant uploaded HTML file and preserves unrelated files and content

#### Scenario: Owner edits uploaded styles or scripts
- **WHEN** the owner instructs the agent to change a style or behavior supported by the uploaded CSS or JavaScript
- **THEN** the agent updates the relevant validated file and reports the modified file

### Requirement: Uploaded File Safety Validation
The system SHALL revalidate every set of AI-generated file changes before publishing it.

#### Scenario: Unsafe edit rejected
- **WHEN** an AI-generated edit introduces a forbidden server-side marker, cryptomining signature, dangerous external redirect, path traversal or oversized file
- **THEN** the system rejects the edit without replacing the published files and returns a clear validation error

#### Scenario: Safe edit succeeds atomically
- **WHEN** an AI-generated edit passes validation
- **THEN** the system applies the changed files as one publish operation and leaves unrelated uploaded files unchanged

### Requirement: Uploaded Site Ownership
The system SHALL only expose AI customization for an uploaded static site to its owner or an administrator.

#### Scenario: Owner customizes uploaded site
- **WHEN** the owner sends an instruction for an uploaded site
- **THEN** the system processes the instruction and returns the customization result

#### Scenario: Non-owner is denied
- **WHEN** a non-owner attempts to customize an uploaded site
- **THEN** the system denies the request and does not modify files

### Requirement: Locate the Target Text in Large Files
When the AI agent edits an uploaded static site, the system SHALL find the part of each file relevant to the instruction before calling the model, regardless of where it sits in the file, and SHALL send the model that part of the original source instead of only the beginning of the file. The amount of file content sent per instruction SHALL be bounded by a fixed budget that does not grow with the size of the site.

#### Scenario: Text far from the start of a large page
- **WHEN** the owner asks to change text that sits beyond the first 12,000 characters of a large HTML file
- **THEN** the model receives the surrounding source of that text and the edit is applied to it

#### Scenario: Instruction names the text in quotes
- **WHEN** the instruction quotes a phrase
- **THEN** the occurrences of that phrase are located first, ignoring case and accents

#### Scenario: Script and style bodies are not sent as page text
- **WHEN** the system builds the visible-text map of an HTML file
- **THEN** the content of inline `<script>` and `<style>` blocks and `data:` URIs is left out

#### Scenario: Bounded cost
- **WHEN** the site has many large files
- **THEN** the file context sent for one instruction does not exceed the fixed budget

### Requirement: Unambiguous Replacement in Uploaded Files
The system SHALL apply a literal replacement to an uploaded file only when the text to replace occurs exactly once in that file. When it occurs more than once, the system SHALL refuse the edit, change nothing, and ask for more surrounding text.

#### Scenario: Text occurs once
- **WHEN** the text to replace occurs exactly once
- **THEN** it is replaced and the site is republished

#### Scenario: Text occurs several times
- **WHEN** the text to replace occurs more than once in the file
- **THEN** the system answers with `422`, `code: "not_understood"` and a message asking the owner to include more context, and the files are unchanged

### Requirement: Honest Answer When Nothing Is Found
When the agent cannot locate the text an instruction refers to, the response SHALL be `422` with `code: "not_understood"` and guidance to quote the exact text, and SHALL NOT expose the model's raw explanation.

#### Scenario: Text not present in the site
- **WHEN** the instruction refers to text that does not exist in any file
- **THEN** the response is `422` with `code: "not_understood"`, the quota is not consumed and the files are unchanged
