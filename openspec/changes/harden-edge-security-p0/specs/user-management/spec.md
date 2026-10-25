## MODIFIED Requirements

### Requirement: Super User Configuration
The system SHALL configure a super user from credentials supplied through the process environment at deployment time. No credential SHALL be stored in a versioned file in the repository, and no default or fallback password SHALL exist. When the credentials are absent, the system SHALL fail closed by not seeding an administrator and reporting the misconfiguration, rather than creating an account with a known password.

#### Scenario: Super user login
- **WHEN** a user attempts to log in with the credentials supplied through the environment
- **THEN** they are granted access with super user privileges

#### Scenario: Repository contains no real credentials
- **WHEN** the repository working tree is inspected
- **THEN** it contains only an example file with placeholder values and no usable administrator password

#### Scenario: Missing credentials fail closed
- **WHEN** the service starts without administrator credentials configured
- **THEN** no administrator account is seeded with a default password and the misconfiguration is reported clearly

#### Scenario: Credentials can be rotated
- **WHEN** the administrator credentials are rotated in the environment and the service restarts
- **THEN** authentication uses the new credentials and the previous password no longer grants access
