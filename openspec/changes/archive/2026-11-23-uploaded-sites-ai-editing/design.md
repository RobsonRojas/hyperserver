## Context

See proposal.md for motivation. The platform already exposes `/api/agent`, an AI/regex customizer in `ai-landing-engine/site_agent.py`, and an agent chat in `admin-panel/index.html`. Uploaded sites are stored as raw static files under `ai-landing-engine/output/<domain>/`, but the customizer currently assumes template data and rendering helpers.

## Goals / Non-Goals

**Goals:**
- Route AI customization for uploaded static sites through the existing `/api/agent` authorization and response flow.
- Resolve whether a site is template-based or uploaded from the `UserSite.template_name` value or an equivalent persisted marker.
- Add static-file tools that modify allowed HTML, CSS and JavaScript files inside the site output directory.
- Reuse the upload validator after AI edits and publish changes atomically.
- Refresh the panel preview and report modified files.

**Non-Goals:**
- Creating a general-purpose code editor or arbitrary file system API.
- Allowing uploaded binary assets or server-side runtimes.
- Re-rendering uploaded sites through template `site_render.py`.
- Changing the existing deterministic-first and LLM fallback interpretation policy.

## Decisions

### Decision 1: Detect uploaded sites from persisted template metadata
- **Chosen Option**: Treat sites with `template_name == "custom"`, produced by the upload endpoint, as uploaded static sites.
- **Rationale**: The value is already persisted and shared with the `/api/sites` response, avoiding a new database migration for the initial implementation.
- **Alternatives Considered**: Directory markers or separate database columns. These add new state without an existing need.

### Decision 2: Add static-file mutations behind the existing agent tools
- **Chosen Option**: Add an uploaded-site execution branch to `site_agent.apply_instruction()` that uses explicit text replacement and scoped CSS/JavaScript operations instead of an unrestricted shell or Python file API.
- **Rationale**: Existing instructions are interpreted by a closed tool catalog and should keep the same validation and rollback model.
- **Alternatives Considered**: Letting the LLM write raw files. This bypasses path and security controls and is incompatible with the existing threat validation.

### Decision 3: Snapshot and atomic validation for static edits
- **Chosen Option**: Snapshot the allowed files, apply the tool against the snapshot, validate the resulting package with `site_upload_validator.py`, then swap the changed files into the output directory.
- **Rationale**: Validation must occur after LLM-generated edits and before publication, and unrelated files must remain unchanged.
- **Alternatives Considered**: Editing files in place and validating afterward. This could expose unsafe or partial changes and requires rollback logic.

### Decision 4: Uploaded sites skip template re-rendering
- **Chosen Option**: Return the modified file list and refresh the panel frame without calling `site_render.py`.
- **Rationale**: Uploaded sites have no template data or generated page graph.
- **Alternatives Considered**: Running template rendering with a synthetic data model. This would overwrite or fail to preserve arbitrary uploaded markup.

## Risks / Trade-offs

- **[Risk] The LLM can generate unsupported or destructive markup.** → Mitigation: closed tool catalog, strict file allowlist, post-edit validator, snapshot rollback, and response limits.
- **[Risk] Arbitrary text replacement could alter multiple occurrences.** → Mitigation: require scoped match resolution and report ambiguous matches instead of applying a broad change.
- **[Risk] CSS/JavaScript edits could remain syntactically invalid.** → Mitigation: validate UTF-8, paths and forbidden signatures; add syntax checks where the local toolchain supports them, while preserving the existing security-first policy.
- **[Risk] Existing template customizer behavior may regress.** → Mitigation: keep the template branch unchanged and add uploaded-site detection before static-only tools are exposed.

## Migration Plan

No database migration is required. Deploy the validator and agent changes with the edge binary, then verify uploaded-site instructions through the existing API. Rollback is limited to disabling or rejecting static customizer tool calls while template customization remains active.
