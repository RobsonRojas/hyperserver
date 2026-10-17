# hosting-admin-panel Specification

## Purpose
Provides a web interface for administrators and application owners to efficiently manage hosted applications and user access.
## Requirements
### Requirement: Admin Application Management
The system SHALL allow users with the administrator role to view, modify, and delete any hosted application.

#### Scenario: Admin views applications
- **WHEN** an administrator accesses the application list
- **THEN** they see all applications in the system

### Requirement: Owner Application Management
The system SHALL allow users with the application owner role to view and modify only their own hosted applications.

#### Scenario: Owner views applications
- **WHEN** an application owner accesses the application list
- **THEN** they see only the applications assigned to them

### Requirement: End-User Access to the Panel
In addition to administrators, the panel SHALL serve authenticated end users with access to
their own profile, password and sites, without exposing administrator-only functions.

#### Scenario: End user signs in
- **WHEN** a standard user signs in to the panel
- **THEN** the user sees their dashboard with profile, password and their own sites

#### Scenario: Administrator-only functions are hidden
- **WHEN** a standard user uses the panel
- **THEN** administrator-only functions are not available to that user

