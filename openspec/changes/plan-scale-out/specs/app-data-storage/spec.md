## MODIFIED Requirements

### Requirement: Data Storage
The system SHALL persist user and application data in a relational database accessed through a repository abstraction. In single-node mode the database SHALL be embedded (SQLite); in cluster mode it SHALL be an external relational database. Both modes SHALL expose the same application behavior and SHALL use the same migration mechanism.

#### Scenario: Save application data
- **WHEN** an application's details are updated
- **THEN** the changes are persisted to the configured database

#### Scenario: Single-node uses embedded storage
- **WHEN** the platform runs in single-node mode
- **THEN** data is persisted in the embedded SQLite database

#### Scenario: Cluster uses external storage
- **WHEN** the platform runs in cluster mode
- **THEN** data is persisted in the configured external database and readable from every node
