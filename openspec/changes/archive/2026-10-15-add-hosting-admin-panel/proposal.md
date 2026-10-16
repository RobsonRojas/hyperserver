## Why

The system currently lacks a web-based interface for managing hosted applications, making administration difficult. A web admin panel is needed for both system administrators and application owners to efficiently manage their hosted applications. Additionally, a robust backend is required to manage user authentication, roles, and application data using a structured SQLite database with a C++ ORM, ensuring maintainability through migrations and seeding.

## What Changes

- Create a web admin panel accessible by system administrators and application owners.
- Implement a user management system storing login credentials securely in a database.
- Add support for three user roles: super user (configured via deployment `.env` file), system administrators, and application owners.
- Implement backend data storage for hosted applications using SQLite and a C++ ORM.
- Introduce database migration and seeding mechanisms for controlled schema evolution.

## Capabilities

### New Capabilities
- `hosting-admin-panel`: A web interface for administrators and application owners to manage their hosted applications.
- `user-management`: Authentication and role-based access control (super user, admin, app owner) backed by a database.
- `app-data-storage`: Backend storage for application data using SQLite and a C++ ORM, including migration and seeding support.

### Modified Capabilities
- None

## Impact

- **Frontend**: New web-based administration panel.
- **Backend (C++)**: Integration of an ORM for SQLite, implementation of authentication, role management, and database migration/seeding systems.
- **Deployment**: The deployment process will now require an `.env` file to configure the initial super user credentials.
