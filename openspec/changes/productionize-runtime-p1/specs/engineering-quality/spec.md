## Purpose

Keeps the C++ edge host testable and the specifications trustworthy, so that changes are validated automatically and a spec can no longer drift from delivered behavior.

## ADDED Requirements

### Requirement: Automated Unit Tests for Core Modules
The system SHALL include automated unit tests for the pure logic of the edge host, covering at minimum HTTP request parsing, static path confinement, HMAC signature verification and route matching. These tests SHALL be deterministic, SHALL NOT require network access, and SHALL run in continuous integration on every push and pull request.

#### Scenario: Parser tests cover compatible and malformed input
- **WHEN** the unit-test suite runs
- **THEN** it exercises case-insensitive headers, CRLF/LF terminators, duplicate headers and malformed requests

#### Scenario: Path confinement tests cover traversal
- **WHEN** the unit-test suite runs
- **THEN** it verifies that traversal attempts are rejected and legitimate nested paths are accepted

#### Scenario: Regression fails the build
- **WHEN** a change breaks a covered behavior
- **THEN** continuous integration fails before the change can be merged

### Requirement: Coverage Gate
Continuous integration SHALL measure coverage of the tested C++ modules and SHALL fail when coverage falls below a configured minimum, so that new logic is not added without tests.

#### Scenario: Coverage below the minimum blocks merge
- **WHEN** a change reduces module coverage below the configured threshold
- **THEN** the pipeline fails and reports the uncovered areas

### Requirement: Spec-to-Code Traceability
The project SHALL maintain a traceability check that maps each capability requirement changed by a delivery to an automated test or an explicit manual verification note. A change SHALL NOT be considered done while a modified requirement has no corresponding verification, and specifications SHALL be corrected when delivered behavior diverges from them.

#### Scenario: Requirement without verification blocks completion
- **WHEN** a change modifies a requirement but provides no automated test or documented manual verification
- **THEN** the definition-of-done check fails for that change

#### Scenario: Stale spec mention is corrected
- **WHEN** a specification describes behavior the code does not implement (for example, a transport or AI capability no longer present)
- **THEN** the specification is corrected or the implementation is delivered as part of the same change
