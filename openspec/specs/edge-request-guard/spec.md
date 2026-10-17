# edge-request-guard Specification

## Purpose

Confines static file delivery to the directory tree the server intends to expose, so a
request can never read files outside the admin panel or a site's generated output.

## Requirements

### Requirement: Static File Path Confinement
The system SHALL resolve every static file request against its intended root directory and
SHALL reject a request whose resolved path falls outside that root, returning `404 Not Found`
without disclosing whether the target file exists.

#### Scenario: Traversal out of the admin root
- **WHEN** a client requests `/admin/../edge-host/src/auth.h`
- **THEN** the system returns `404` and does not return the source file

#### Scenario: Traversal out of a site output root
- **WHEN** a client requests `/site/<domain>/../../../../etc/passwd`
- **THEN** the system returns `404` and does not return the target file

#### Scenario: Traversal through the Host-based route
- **WHEN** a Host-based request resolves to a path that escapes the site output root
- **THEN** the system returns `404` and does not return the target file

#### Scenario: Legitimate nested asset is served
- **WHEN** a client requests a static asset that resolves inside the intended root
- **THEN** the system returns the file with the correct content type
