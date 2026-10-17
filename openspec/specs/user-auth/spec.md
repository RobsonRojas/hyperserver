# user-auth Specification

## Purpose
Provides secure user authentication including login, registration, and password recovery with session management.
## Requirements
### Requirement: User Registration
The system SHALL allow new users to register with email/username and password.

#### Scenario: Successful registration
- **WHEN** a user provides valid registration details
- **THEN** the system creates an account and redirects to login/dashboard

### Requirement: User Login
The system SHALL authenticate users with valid credentials.

#### Scenario: Successful login
- **WHEN** a user submits correct credentials
- **THEN** the system creates a session and grants access to dashboard

### Requirement: Password Recovery
The system SHALL allow users to recover/reset their password via secure token.

#### Scenario: Password recovery
- **WHEN** a user requests password recovery
- **THEN** the system issues a reset token/link and validates it to set a new password

### Requirement: Session Management
The system SHALL manage authenticated sessions securely.

#### Scenario: Logout
- **WHEN** a user logs out
- **THEN** the session is invalidated

### Requirement: Secure Password Storage
The system SHALL store a unique random salt for each account and compute the stored password
hash using that per-account salt, so that two accounts with the same password do not share the
same stored hash. Password verification SHALL compare the derived value without leaking
whether the account exists.

#### Scenario: Identical passwords produce different hashes
- **WHEN** two accounts are created with the same password
- **THEN** their stored salts differ and their stored password hashes differ

#### Scenario: Correct password verifies
- **WHEN** a user authenticates with the correct password
- **THEN** the system accepts the credentials

#### Scenario: Wrong password is rejected
- **WHEN** a user authenticates with an incorrect password
- **THEN** the system rejects the credentials

### Requirement: Out-of-Band Password Reset Delivery
The system SHALL NOT return the password reset token in the API response body unless an
explicit development mode is enabled. In normal operation the reset token SHALL be delivered
through an out-of-band channel and the response SHALL only acknowledge the request.

#### Scenario: Reset token is not exposed in production
- **WHEN** a user requests password recovery with development mode disabled
- **THEN** the response does not contain the reset token

#### Scenario: Reset token is available in development mode
- **WHEN** development mode is enabled and a user requests password recovery
- **THEN** the response contains the reset token for local testing

### Requirement: Abuse Protection and Enumeration Resistance
The system SHALL rate limit authentication operations (registration, login and password
recovery) per client and SHALL respond uniformly whether or not an account exists, so that
accounts cannot be enumerated and credentials cannot be brute forced.

#### Scenario: Repeated failed logins are throttled
- **WHEN** a client exceeds the allowed number of failed login attempts in the window
- **THEN** further attempts receive `429 Too Many Requests` until the window resets

#### Scenario: Recovery does not reveal account existence
- **WHEN** password recovery is requested for an unknown identifier and for a known identifier
- **THEN** both responses are indistinguishable in status and body

### Requirement: Session Expiry and Token Storage
The system SHALL generate session tokens from a cryptographically secure source, SHALL store
only a hashed form of the token at rest, and SHALL expire sessions after a bounded lifetime and
purge expired sessions.

#### Scenario: Expired session is rejected
- **WHEN** a request presents a session token whose lifetime has elapsed
- **THEN** the system responds `401 Unauthorized`

#### Scenario: Tokens are not stored in plaintext
- **WHEN** the session store is inspected
- **THEN** it contains a hashed token rather than the token returned to the client

#### Scenario: Logout invalidates the session
- **WHEN** a user logs out
- **THEN** the session is invalidated and subsequent requests with that token are rejected

