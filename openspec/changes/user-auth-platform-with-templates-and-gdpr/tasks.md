## 1. Data Model & Migrations

- [x] 1.1 Add migrations for password_resets table (token, user_id, expires_at, used)
- [x] 1.2 Add migrations for user_sites table (id, user_id, domain, name, template, created_at)
- [x] 1.3 Add migrations for consents table (id, user_id, consent_type, granted_at, ip, user_agent)
- [x] 1.4 Extend users table if needed (email, created_at)

## 2. Auth Flows (Backend)

- [x] 2.1 Implement registration endpoint with validation and password hashing
- [x] 2.2 Implement login endpoint with session creation
- [x] 2.3 Implement password recovery request (issue token)
- [x] 2.4 Implement password reset (validate token, set new password)
- [x] 2.5 Implement logout/session invalidation

## 3. User Dashboard & Profile

- [x] 3.1 Add dashboard routes/UI (menu: Profile, Password, Sites)
- [x] 3.2 Add profile edit endpoint/UI
- [x] 3.3 Add password change endpoint/UI (authenticated)
- [x] 3.4 Add auth middleware/checks

## 4. Sites Management

- [x] 4.1 Add sites list endpoint/UI for authenticated user
- [x] 4.2 Add create site flow UI (template selection)
- [x] 4.3 Implement create site logic (instantiate from template, assign ownership)
- [x] 4.4 Add open site view (rendered site) with AI agent UI
- [x] 4.5 Enforce ownership/permissions on site access and customization

## 5. AI Agent UI Integration

- [x] 5.1 Add agent chat UI component
- [x] 5.2 Wire agent UI to customizer backend
- [x] 5.3 Show/hide agent controls based on ownership

## 6. GDPR/LGPD Compliance

- [x] 6.1 Add consent capture on registration/data collection points
- [x] 6.2 Add data export endpoint (user-scoped)
- [x] 6.3 Add data deletion request/processing flow
- [x] 6.4 Add privacy policy page
- [x] 6.5 Add retention policy enforcement

## 7. Integration & Testing

- [x] 7.1 Integrate template selection with sites management
- [x] 7.2 Update existing customizer to check permissions
- [x] 7.3 Add basic tests for auth flows
- [x] 7.4 End-to-end test: register/login/create site/customize
