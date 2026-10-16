# user-dashboard Specification

## Purpose
Provides a user dashboard with profile management, password change, and access to sites management.
## Requirements
### Requirement: Dashboard Access
Authenticated users SHALL see a dashboard with a menu and overview.

#### Scenario: Access dashboard
- **WHEN** an authenticated user visits the dashboard
- **THEN** the system shows dashboard with menu options (Profile, Password, Sites)

### Requirement: Edit Profile
Users SHALL be able to edit their profile details.

#### Scenario: Edit profile
- **WHEN** a user updates profile fields
- **THEN** the system persists changes and shows confirmation

### Requirement: Change Password
Users SHALL be able to change their password when authenticated.

#### Scenario: Change password
- **WHEN** a user submits current and new passwords
- **THEN** the system validates and updates the password

