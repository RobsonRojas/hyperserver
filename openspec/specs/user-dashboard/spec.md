# user-dashboard Specification

## Purpose
Provides a user dashboard with profile management, password change, and access to sites management.
## Requirements
### Requirement: Dashboard Access
Authenticated users SHALL see a dashboard with a menu and overview. The dashboard SHALL provide, for each of the user's sites, access to that site's structured content editor in addition to the profile, password and sites views.

#### Scenario: Access dashboard
- **WHEN** an authenticated user visits the dashboard
- **THEN** the system shows dashboard with menu options (Profile, Password, Sites)

#### Scenario: Open the content editor from the dashboard
- **WHEN** an authenticated user selects the content editor for one of their sites
- **THEN** the system opens the structured editor for that site, scoped to the user's permission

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

