## Why

The system currently lacks user authentication (login, registration, password recovery), a user dashboard with profile management, and a way for users to create and manage sites using the existing templates. Also, the platform must be compliant with GDPR (LGPD in Portuguese context).

## What Changes

- Add user authentication (login, registration, password recovery) with secure credential storage.
- Add user dashboard with menu for profile editing, changing password, and managing sites.
- Add sites management: list of user sites, open site (rendered view), and "Create site" flow that lets user select a template and opens the rendered site with the AI agent ready for customization.
- Add GDPR/LGPD support: consent management, data portability/deletion/export, privacy policy, and retention controls.

## Capabilities

### New Capabilities
- `user-auth`: Login, registration, password recovery flows and session management.
- `user-dashboard`: Dashboard view with menu for profile, password, sites; profile editing and password change.
- `sites-management`: User's site list, create site flow (template selection), open rendered site view with AI agent interface.
- `ai-site-customizer-ui`: UI for the AI agent to customize the rendered site.
- `gdpr-compliance`: GDPR/LGPD features (consent, data export/deletion, policy, audit/logging as needed).

### Modified Capabilities
- `site-templates`: Ensure template selection is integrated into the create site flow.
- `ai-site-customizer`: Integrate with UI/permissions so only owners can customize their sites.

## Impact

- Backend (edge-host/C++ + ai-landing-engine/Python) to support auth, sessions, user/site ownership.
- Frontend/admin panel additions for login, registration, dashboard, sites UI, agent chat UI.
- Data model changes: users table, password reset tokens, user_sites, consents.
- GDPR: new endpoints/flows and data lifecycle handling.
- Integration with existing rendering/agent.
