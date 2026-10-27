## MODIFIED Requirements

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
