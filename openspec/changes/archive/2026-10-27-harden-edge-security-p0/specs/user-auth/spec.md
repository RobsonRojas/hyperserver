## MODIFIED Requirements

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

## ADDED Requirements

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
