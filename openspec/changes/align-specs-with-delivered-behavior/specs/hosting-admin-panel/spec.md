## ADDED Requirements

### Requirement: End-User Access to the Panel
In addition to administrators, the panel SHALL serve authenticated end users with access to
their own profile, password and sites, without exposing administrator-only functions.

#### Scenario: End user signs in
- **WHEN** a standard user signs in to the panel
- **THEN** the user sees their dashboard with profile, password and their own sites

#### Scenario: Administrator-only functions are hidden
- **WHEN** a standard user uses the panel
- **THEN** administrator-only functions are not available to that user
