## Why

`./deploy.sh` currently reaches CMake and stops with a low-level “Could NOT find PostgreSQL” error when the PostgreSQL client development files are absent. The repository’s documented prerequisites do not mention this required dependency, leaving deployers without a clear way to prepare the host or understand the failure.

## What Changes

- Check required native build dependencies before starting the deployment build and report an actionable error when PostgreSQL client development files are missing.
- Document the PostgreSQL development package alongside the other build prerequisites.
- Keep dependency installation manual; the deployment script will not modify the host.

## Capabilities

### New Capabilities
- `deployment-prerequisites`: The deployment workflow checks and explains missing native build prerequisites before compiling.

### Modified Capabilities
- None.

## Impact

- `deploy.sh` preflight behavior and deployment documentation in `README.md`.
- Linux build hosts; no runtime API or application dependency changes.
