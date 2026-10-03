## 1. Setup Database ORM

- [x] 1.1 Integrate `sqlite_orm` into the C++ project
- [x] 1.2 Establish the initial SQLite database connection and verify it works

## 2. Migrations and Seeding

- [x] 2.1 Implement the migration runner and `schema_migrations` tracking
- [x] 2.2 Create the initial migration file for User and Role tables
- [x] 2.3 Create the migration file for Application data tables
- [x] 2.4 Implement the seed runner mechanism

## 3. User Authentication and `.env`

- [x] 3.1 Integrate a `.env` parser (e.g., `cpp-dotenv`)
- [x] 3.2 Implement the super user seeding logic that reads from `.env` on startup
- [x] 3.3 Create the C++ ORM structs for User and Role
- [x] 3.4 Implement the authentication logic (password hashing and verification)

## 4. Web Admin Panel API

- [x] 4.1 Define the C++ ORM struct for Hosted Applications
- [x] 4.2 Create the REST API endpoint for user login and session creation
- [x] 4.3 Create the REST API endpoints for listing applications (enforcing admin vs owner visibility)
- [x] 4.4 Create the REST API endpoints for creating, modifying, and deleting applications (with role checks)

## 5. Web Admin Panel Frontend

- [x] 5.1 Set up the static file serving for the SPA
- [x] 5.2 Build the Vue.js login page and integrate with the login API
- [x] 5.3 Build the main dashboard to list applications (using the API)
- [x] 5.4 Build the forms to modify and delete applications from the dashboard
