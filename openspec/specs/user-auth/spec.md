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
The system SHALL store a unique random salt for each account and compute the stored password hash using that per-account salt, so that two accounts with the same password do not share the same stored hash. Password verification SHALL compare the derived value without leaking whether the account exists. The password derivation SHALL use a deliberately expensive, memory-hard or iterated function with a work factor at or above the current minimum recommended for the chosen algorithm, SHALL identify the algorithm and parameters in the stored value, and SHALL transparently re-hash a stored password at login when it uses weaker legacy parameters.

#### Scenario: Identical passwords produce different hashes
- **WHEN** two accounts are created with the same password
- **THEN** their stored salts differ and their stored password hashes differ

#### Scenario: Correct password verifies
- **WHEN** a user authenticates with the correct password
- **THEN** the system accepts the credentials

#### Scenario: Wrong password is rejected
- **WHEN** a user authenticates with an incorrect password
- **THEN** the system rejects the credentials

#### Scenario: Legacy hash is upgraded on login
- **WHEN** a user with a password stored under weaker legacy parameters logs in successfully
- **THEN** the stored hash is replaced with one produced under the current parameters without changing the password

#### Scenario: Stored value identifies algorithm and cost
- **WHEN** the password store is inspected
- **THEN** each value records the algorithm and work factor used, so the cost can be audited

### Requirement: Out-of-Band Password Reset Delivery
The system SHALL NOT return the password reset token in the API response body unless an explicit development mode is enabled. In normal operation the reset token SHALL be delivered out of band via the transactional e-mail subsystem to the address registered on the account, and the response SHALL only acknowledge the request. The reset token SHALL NOT be written to process logs in any mode.

#### Scenario: Reset token is not exposed in production
- **WHEN** a user requests password recovery with development mode disabled
- **THEN** the response does not contain the reset token

#### Scenario: Reset token is delivered by e-mail
- **WHEN** a user requests password recovery with development mode disabled and SMTP configured
- **THEN** an e-mail containing the reset token is sent to the address registered on the account

#### Scenario: Failed e-mail delivery does not leak the token
- **WHEN** password recovery is requested and e-mail delivery fails
- **THEN** the response still does not contain the token and no log record contains it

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

### Requirement: Password Reset Token Storage and Expiry
The system SHALL store only a hashed form of a password reset token, never the token itself. A reset token SHALL expire after a short bounded lifetime, SHALL be usable at most once, and SHALL be invalidated when a new reset is requested or when the password changes. The raw token SHALL NOT be written to logs in any mode.

#### Scenario: Reset tokens are not stored in plaintext
- **WHEN** the reset-token store is inspected
- **THEN** it contains a hashed value rather than the token delivered to the user

#### Scenario: Expired reset token is rejected
- **WHEN** a user submits a reset token after its lifetime has elapsed
- **THEN** the system rejects the reset and does not change the password

#### Scenario: Reset token cannot be reused
- **WHEN** a reset token has already been used to set a new password
- **THEN** a second attempt with the same token is rejected

#### Scenario: Requesting a new reset invalidates the previous token
- **WHEN** a user requests password recovery twice
- **THEN** only the most recent token can reset the password

#### Scenario: Raw reset token never reaches the logs
- **WHEN** password recovery succeeds or fails
- **THEN** no log record contains the raw reset token


### Requirement: Password visibility toggle
The panel SHALL let the user reveal and hide the password they are typing in every password field: login, account creation, password recovery and password change (both the current and the new password). A password field SHALL be hidden by default. The control SHALL be operable by keyboard, SHALL expose its state to assistive technologies, and SHALL NOT submit the form. Revealing a password SHALL NOT change what is sent to the server or how it is stored.

#### Scenario: Reveal the password on login
- **WHEN** a user types a password on the login screen and activates the show-password control
- **THEN** the typed password becomes visible in the field and the control offers to hide it again

#### Scenario: Hide it again
- **WHEN** the password is visible and the user activates the control again
- **THEN** the field masks the password

#### Scenario: Reveal the current and the new password when changing it
- **WHEN** a signed-in user opens the password change screen
- **THEN** the current password and the new password each have their own control, and revealing one does not reveal the other

#### Scenario: Hidden by default
- **WHEN** a password screen is opened
- **THEN** every password field masks its content

#### Scenario: Hidden again after leaving or submitting
- **WHEN** a password was revealed and the user submits the form or navigates to another screen
- **THEN** the field is masked the next time it is shown

#### Scenario: Control does not submit the form
- **WHEN** the user activates the show-password control
- **THEN** the form is not submitted and the typed value is kept

#### Scenario: Control is accessible
- **WHEN** a keyboard or screen-reader user reaches the control
- **THEN** it can be focused and activated with the keyboard, and it announces whether the password is currently shown or hidden
