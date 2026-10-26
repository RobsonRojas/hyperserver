## Purpose

Keeps the production edge host in step with the `main` branch: every push or merge to `main` that passes CI is built and deployed to the server, with a health check and automatic rollback when the new version does not start.

## ADDED Requirements

### Requirement: Deploy On Main
The system SHALL deploy the application to production after every push or merge to the `main` branch whose CI run succeeded. The deploy SHALL obtain the code of that commit, build the edge host in Release mode, update the engine, the admin panel and the migrations, and restart the production service.

#### Scenario: Merge to main deploys the new version
- **WHEN** a commit reaches `main` and the CI run for it succeeds
- **THEN** the production service runs the build of that commit and the commit SHA is recorded for the active release

#### Scenario: Failed CI blocks the deploy
- **WHEN** the CI run for a commit on `main` fails
- **THEN** no deploy starts for that commit and the production version is unchanged

### Requirement: Verified Activation
The system SHALL activate a new release only after the new version answers its health check. The health check SHALL use the local `/healthz` endpoint.

#### Scenario: Healthy release is activated
- **WHEN** the new release starts and `/healthz` returns `ok` within the timeout
- **THEN** the new release becomes the active one and the previous one is kept for rollback

#### Scenario: Unhealthy release is rolled back
- **WHEN** the new release does not answer `/healthz` with `ok` within the timeout
- **THEN** the previous release is reactivated, the service is restarted on it, and the deploy is reported as failed

### Requirement: Rollback
The system SHALL keep the previous release available so that the production service can return to it, either automatically (failed health check) or manually by an operator.

#### Scenario: Manual rollback
- **WHEN** an operator selects the previous release on the server
- **THEN** the active release is switched back and the service restarts on it without rebuilding

### Requirement: Single Deploy At A Time
The system SHALL run at most one deploy at a time. A newer push SHALL replace a deploy that is waiting to start, and SHALL NOT interrupt a deploy that is already running.

#### Scenario: Two merges in quick succession
- **WHEN** two commits reach `main` while a deploy is running
- **THEN** the running deploy completes and only the latest waiting commit is deployed afterwards

### Requirement: Secrets Stay On The Server
The deploy SHALL NOT read, write or transmit secrets. Environment files and the database SHALL remain on the server and SHALL NOT be changed by the deploy. Deploy credentials SHALL have only the permissions needed to update the release directory and restart the service.

#### Scenario: Deploy does not touch configuration
- **WHEN** a deploy completes
- **THEN** the environment file and the production database are unchanged by the deploy process
