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
