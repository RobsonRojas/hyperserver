## Context

The system currently runs as a C++ backend but lacks a unified data storage mechanism and an administration interface. We are integrating an SQLite database, a C++ ORM, and a web admin panel. See `proposal.md` for the motivation behind these changes.

## Goals / Non-Goals

**Goals:**
- Provide a clear architecture for serving the web admin panel from the C++ backend.
- Define the ORM and database migration strategy for SQLite.
- Establish how the `.env` configuration initializes the super user.

**Non-Goals:**
- Building a complex frontend framework setup; the frontend will be kept lightweight.
- Supporting databases other than SQLite.

## Decisions

### 1. Database ORM: `sqlite_orm`
- **Rationale**: `sqlite_orm` is a lightweight, header-only C++ ORM that provides type-safe SQLite database interactions. It requires no separate compilation step and integrates easily into existing C++ projects.
- **Alternatives Considered**: ODB (requires a specialized compiler step which complicates the build process), raw SQLite C API (verbose and error-prone).

### 2. Migrations and Seeding
- **Rationale**: We will use a custom lightweight migration runner. A `schema_migrations` table will track applied migrations. Migrations will be stored as plain `.sql` files in a `migrations/` directory. On startup, the C++ application will read this directory, compare with the `schema_migrations` table, and execute new SQL files sequentially. A similar approach will be used for seeding (`seeds/` directory).
- **Alternatives Considered**: Heavyweight migration tools like Flyway (requires Java) or Goose (requires Go). We want to keep the stack self-contained.

### 3. Web Admin Panel Architecture
- **Rationale**: The C++ backend will serve a REST API and expose static files for the frontend. The frontend will be a Single Page Application (SPA) built with a lightweight framework (e.g., Vue.js or vanilla JS/HTML/CSS) to keep the build simple.
- **Alternatives Considered**: Server-side rendering (C++ templating libraries are scarce and complex), separating frontend into a different server (adds deployment complexity).

### 4. Super User Configuration
- **Rationale**: We will use a C++ `.env` parser library (e.g., `cpp-dotenv`). On startup, if the database has no super user, the system reads `SUPERUSER_LOGIN` and `SUPERUSER_PASSWORD` from `.env`, hashes the password, and seeds the super user account into the database.
- **Alternatives Considered**: Hardcoding credentials (insecure), interactive CLI prompt (breaks automated deployments).

## Risks / Trade-offs

- **Risk**: SQLite concurrency limitations during high admin traffic.
  - **Mitigation**: Admin panel usage is expected to be low-concurrency. SQLite handles this well with Write-Ahead Logging (WAL) enabled.
- **Risk**: C++ ORM schema changes might get out of sync with raw SQL migrations.
  - **Mitigation**: Enforce a strict workflow where ORM struct changes are always accompanied by a corresponding SQL migration file.
