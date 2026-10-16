# ai-landing-engine Specification

## Purpose
Generates highly optimized, semantic static HTML landing pages from user prompts via an external LLM pipeline using strict JSON schemas.
## Requirements
### Requirement: JSON Schema Validation
The system MUST validate LLM outputs against a predefined JSON schema containing `domain`, `seo`, `branding`, and `sections` before compiling the site.

#### Scenario: Invalid LLM output
- **WHEN** the LLM generates a response missing the `seo.schema_type` property
- **THEN** the validation fails and the engine retries or aborts the generation process.

### Requirement: Static Site Assembly
The system SHALL compile the validated JSON into semantic HTML5 and inline atomic CSS (under 12 KB).

#### Scenario: Assembly of hero section
- **WHEN** the JSON specifies a hero section with a primary color
- **THEN** the engine outputs a `<section>` tag with inline CSS applying the primary color.

### Requirement: Atomic Deploy Protocol
The engine MUST package the generated assets into a tarball and send it to the edge host via an authenticated webhook (`X-Tenant-Signature`).

#### Scenario: Deployment to Host
- **WHEN** the tarball is successfully generated and signed
- **THEN** the host validates the HMAC, unpacks the files, and swaps the `current` symlink atomically.

