# deployment-prerequisites Specification

## Purpose

Makes native build prerequisites for deploying the Edge Host discoverable and ensures missing PostgreSQL client development files produce actionable feedback before compilation begins.

## Requirements

### Requirement: Deployment preflight reports missing PostgreSQL development files
The deployment workflow SHALL check for the PostgreSQL client development files required by the Edge Host build before invoking CMake. If they are unavailable, it SHALL exit unsuccessfully and identify the missing prerequisite with actionable installation guidance without attempting to install packages.

#### Scenario: PostgreSQL development files are unavailable
- **WHEN** a deployer runs `deploy.sh` on a host without the PostgreSQL client development files
- **THEN** the script exits with a non-zero status before invoking CMake and explains which development package to install

#### Scenario: PostgreSQL development files are available
- **WHEN** a deployer runs `deploy.sh` on a host with the required PostgreSQL client development files
- **THEN** the preflight allows the existing deployment build and publication process to continue

### Requirement: Deployment documentation lists native build prerequisites
The deployment documentation SHALL list the PostgreSQL client development files as a required build prerequisite and provide the package name for supported Linux distributions or guidance for finding the distribution equivalent.

#### Scenario: Deployer prepares a Linux build host
- **WHEN** a deployer consults the documented requirements before building
- **THEN** they can identify that PostgreSQL client development files are required and how to obtain them
