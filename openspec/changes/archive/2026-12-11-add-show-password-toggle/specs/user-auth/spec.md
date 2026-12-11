## ADDED Requirements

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
