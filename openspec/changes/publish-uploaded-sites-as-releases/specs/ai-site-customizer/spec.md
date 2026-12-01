## ADDED Requirements

### Requirement: Edits To Uploaded Sites Are Published As Releases
When shared releases are enabled, each change the agent applies to an uploaded static site SHALL be published as a release, so every node serves the edited site. The edit SHALL replace the live files atomically, and a failed validation or write SHALL leave the previous files in place, as today.

#### Scenario: Edit reaches other nodes
- **WHEN** the agent changes a text of an uploaded site on one node
- **THEN** another node that synchronizes serves the changed page

#### Scenario: Failed edit publishes nothing
- **WHEN** an edit is rejected by validation
- **THEN** no release is created and the previous files stay live

#### Scenario: Release failure is reported
- **WHEN** the edit is applied locally but the release cannot be published
- **THEN** the agent's answer reports that the change is not yet on other nodes
