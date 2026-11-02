## Purpose

Mantém as specs principais e a rastreabilidade em dia com o que está implementado.

## ADDED Requirements

### Requirement: Main specs reflect shipped behaviour
The project SHALL archive a change into the main specifications once all its implementation tasks are complete, so the main specifications describe current behaviour.

#### Scenario: Completed change
- **WHEN** every task of a change is checked
- **THEN** the CI reports it as ready to archive until it is archived

#### Scenario: Archived
- **WHEN** the change is archived
- **THEN** its requirements appear in the main specifications

### Requirement: Every requirement is traceable
The project SHALL keep one entry per requirement in the traceability document, naming at least one test and the implementing file, and the gate SHALL fail when a new requirement lacks one.

#### Scenario: New requirement without entry
- **WHEN** a requirement is added to a main specification without a traceability line
- **THEN** the gate fails and names the requirement
