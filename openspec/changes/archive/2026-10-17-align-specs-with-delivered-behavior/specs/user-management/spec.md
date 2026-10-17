## ADDED Requirements

### Requirement: Self-Service Accounts and Roles
The platform SHALL allow visitors to create their own accounts without administrator
intervention and SHALL assign each account a role. Administrators SHALL retain elevated
privileges, and self-service accounts SHALL receive the standard user role.

#### Scenario: Visitor registers an account
- **WHEN** a visitor completes registration
- **THEN** an account is created with the standard user role and the visitor can sign in

#### Scenario: Administrator retains privileges
- **WHEN** an account has the administrator role
- **THEN** it can access administrator-only operations that a standard user cannot
