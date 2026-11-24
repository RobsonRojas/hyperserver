## Context

See proposal.md for motivation. Uploaded static sites already have a separate execution branch in `site_agent.py`, but mode selection is currently inferred from missing template metadata. Upload records also do not expose a formal customization mode through the site API.

## Goals / Non-Goals

**Goals:**
- Introduce an explicit customization mapping for uploaded and template sites.
- Ensure upload creation establishes the mapping before the agent becomes available.
- Generate a static inventory from only allowed HTML/CSS/JS files.
- Route `/api/agent` before deterministic and LLM tool interpretation.
- Preserve template behavior and support existing uploaded sites without migration failure.

**Non-Goals:**
- Moving raw uploaded file contents into the database.
- Exposing unsupported assets as editable customizer targets.
- Changing ownership or validation rules.
- Replacing the existing static upload validator.

## Decisions

### Decision 1: Represent customization mode in site metadata/API
- **Chosen Option**: Expose `customization_mode: template|uploaded-static` on site responses or derive it from an explicit persisted marker.
- **Rationale**: The customizer and panel need the same classification before opening the agent.
- **Alternatives Considered**: Infer entirely from the absence of template metadata. It remains fragile and ambiguous for malformed or migrated sites.

### Decision 2: Keep mapping local to site metadata
- **Chosen Option**: Reuse `template_name == "custom"` as the persisted marker for uploaded-static sites and expose it as a normalized API field.
- **Rationale**: It avoids a database migration and existing upload records already use it.
- **Alternatives Considered**: A separate database column or JSON table. Those add migration complexity without a demonstrated need.

### Decision 3: Build static inventory before LLM interpretation
- **Chosen Option**: `llm_adapter.build_inventory()` SHALL detect uploaded-static mode and return allowed file names plus bounded previews.
- **Rationale**: Template and uploaded sites require different inventories and tool safety boundaries.
- **Alternatives Considered**: Reuse the template inventory. It attempts to parse embedded site data and fails for arbitrary HTML.

### Decision 4: Preserve legacy fallback
- **Chosen Option**: If no normalized mapping is available, classify an existing site using `template_name == "custom"` or no template metadata as uploaded-static, and never as template.
- **Rationale**: Existing uploaded sites must remain usable after deployment.
- **Alternatives Considered**: Disable customization until data migration. This would unnecessarily block already uploaded sites.

## Risks / Trade-offs

- **[Risk] Legacy classification could mislabel malformed template files.** → Mitigation: require known template names for template mode and explicitly keep unknown uploaded/custom markers in static mode.
- **[Risk] Inventory previews expose sensitive content.** → Mitigation: retain bounded previews and never include unsupported files or secrets outside the allowed inventory.
- **[Risk] API shape changes may break old panel clients.** → Mitigation: additive field; fallback to existing `template_name` logic in the panel.

## Migration Plan

No database migration is required. Deploy mapping normalization through existing site responses and upload metadata. Existing uploaded sites remain supported through fallback classification. Roll back by ignoring the normalization field and restoring template/absence-based routing.
