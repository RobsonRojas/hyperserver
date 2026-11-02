## ADDED Requirements

### Requirement: Renderer runs on supported Python versions
The site renderer SHALL run, and SHALL create a site from a template, on every Python 3 version supported for the deployment, including 3.14. No module shipped with the engine SHALL share a name with a module of the Python standard library, so that an engine module never replaces a standard-library module of the interpreter.

#### Scenario: Creating a site on Python 3.14
- **WHEN** a user creates a site from a template on a host whose interpreter is Python 3.14
- **THEN** the renderer finishes and the site's files are generated, with no import error

#### Scenario: Engine module named like a standard-library module
- **WHEN** a module is added to the engine under the name of a standard-library module
- **THEN** the project's automated checks fail and name the module

#### Scenario: Pre-compressed variants are unchanged
- **WHEN** the renderer writes a textual file larger than the compression threshold
- **THEN** the `.gz` and `.br` variants are created next to it exactly as before

### Requirement: Deploy verification exercises the renderer
The deploy verification SHALL run the renderer of the active release and SHALL report a failure when it cannot start, instead of relying only on the health endpoint of the edge host.

#### Scenario: Renderer broken in the active release
- **WHEN** the verification runs and the renderer of the active release exits with an error
- **THEN** the verification reports a failure and exits with a non-zero status

#### Scenario: Renderer healthy
- **WHEN** the verification runs and the renderer lists its templates successfully
- **THEN** the verification reports the renderer check as passed
