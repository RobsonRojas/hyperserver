# accessibility-verification Specification

## Purpose
Faz a acessibilidade ser verificada e não apenas declarada.
## Requirements
### Requirement: Pages have no serious accessibility violations
The project SHALL audit representative pages of every template, the injected elements, the public platform pages and the panel with an automated accessibility engine, and SHALL fail when serious or critical violations appear.

#### Scenario: Clean page
- **WHEN** a representative page is audited
- **THEN** no serious or critical violation is reported

#### Scenario: Regression
- **WHEN** a change introduces an unlabeled control
- **THEN** the audit fails and names the page and element

### Requirement: Exceptions are explicit
The project SHALL keep a short list of accepted exceptions, each with a reason, and SHALL fail on any violation not in the list.

#### Scenario: Unlisted violation
- **WHEN** a violation is found that is not in the exceptions
- **THEN** the audit fails

