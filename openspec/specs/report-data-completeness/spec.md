# report-data-completeness Specification

## Purpose
Garante que o relatório mensal inclua todos os dias do mês.
## Requirements
### Requirement: Reports include every day of the month
The system SHALL include in a monthly report all views of every day of the month, whether or not the raw events of the last day were already consolidated.

#### Scenario: Unconsolidated last day
- **WHEN** the report runs on the first day of the month before the rollup of the last day
- **THEN** the figures include the last day

#### Scenario: Already consolidated
- **WHEN** the rollup already ran
- **THEN** the figures are not counted twice

