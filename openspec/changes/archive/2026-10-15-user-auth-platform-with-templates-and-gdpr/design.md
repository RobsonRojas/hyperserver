## Context

See proposal.md for motivation. The platform currently has edge-host (C++) and ai-landing-engine (Python) with templates and server-side rendering. Existing user management exists in edge-host (users table, auth) but needs to be extended for full auth flows (registration, password recovery), dashboard/sites UI, and GDPR.

## Goals / Non-Goals

**Goals:**
- Extend auth: registration, login, password recovery, session management.
- Add user dashboard with profile/password/sites.
- Add sites management: list/create/open with template selection and AI agent UI.
- Enforce ownership/permissions for customization.
- Add GDPR/LGPD support (consent, export, deletion, policy, retention).
- Integrate with existing templates and customizer.

**Non-Goals:**
- Major redesign of existing rendering engine beyond integration.
- Third-party auth providers (out of scope for MVP).

## Decisions

**Decision 1: Auth & sessions**
- Backend: extend edge-host auth (SQLite) to support registration, password reset tokens, sessions. Hash passwords (bcrypt/argon2). Use secure tokens.
- **Rationale:** Centralize auth in the edge service handling API/UI routes.

**Decision 2: User sites ownership**
- Add `user_sites` table linking users to sites (domain/name/template). Enforce owner-only access to agent/customization.
- **Rationale:** Clear ownership model, supports multi-user.

**Decision 3: Dashboard & UI**
- Add web UI routes under `/dashboard`, `/sites`, `/profile`. Serve via edge-host (existing admin panel pattern) or extend admin panel. Reuse simple HTML/CSS/JS.
- **Rationale:** Consistent with existing architecture.

**Decision 4: GDPR**
- Add consent records, data export endpoint (user-scoped), deletion flow with retention rules. Provide `/privacy` page. Log operations.
- **Rationale:** Compliance requirement.

**Decision 5: Agent UI integration**
- When opening site, load agent chat UI alongside rendered site view; send instructions to existing agent/customizer backend.
- **Rationale:** Leverages existing agent implementation.

## Risks / Trade-offs

- **Risk:** Token security (password reset) → use short-lived random tokens, HTTPS assumed in prod, store hashed.
- **Risk:** Data deletion complexity → soft-delete with retention or hard-delete per policy; need care with generated files.
- **Risk:** UI complexity → keep minimal MVP UI.

## Migration Plan

- Add migrations for new tables (users extensions, password_resets, user_sites, consents).
- Seed minimal roles if needed.
- Backward compatible: existing admin routes unchanged.
