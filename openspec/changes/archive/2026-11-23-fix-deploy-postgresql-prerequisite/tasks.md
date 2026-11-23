## 1. Prerequisite Feedback

- [x] 1.1 Add a preflight to `deploy.sh` that detects missing PostgreSQL client development files before CMake runs and exits with actionable package guidance without installing dependencies.
- [x] 1.2 Verify the preflight allows deployment to continue when PostgreSQL development files are present and stops before CMake when they are absent.

## 2. Documentation

- [x] 2.1 Update the documented Linux build prerequisites with PostgreSQL client development files and a package example or distribution-equivalent guidance.
- [x] 2.2 Review the documented deploy command and preflight output together to ensure the missing-dependency recovery steps are clear.
