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

