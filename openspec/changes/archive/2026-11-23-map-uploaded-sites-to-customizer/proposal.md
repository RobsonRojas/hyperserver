## Why

Uploaded static sites are already detected by the customizer through the absence of template metadata, but this is implicit and fragile. It does not provide a formal mapping from the upload record to the customizer mode, inventory and execution path.

A stable mapping is needed so every uploaded site can reliably open the agent, expose its HTML/CSS/JS files, and route instructions without accidental use of template-only tools or data schemas.

## What Changes

- Persist an explicit customization mode for uploaded static sites: `template` or `uploaded-static`.
- Map uploaded sites to the customizer only after successful upload validation and file publication.
- Build a static-site inventory containing allowed HTML, CSS and JavaScript files for the agent.
- Route `/api/agent` to the static-file customization tools when the mapped mode is `uploaded-static`.
- Keep uploaded sites isolated from template structured data and re-rendering tools.

## Capabilities

### New Capabilities
- `uploaded-site-customizer-mapping`: Maps uploaded static site records and file trees to the appropriate AI customizer mode and inventory.

### Modified Capabilities
- `uploaded-static-ai-editing`: Uploaded sites SHALL be identified by explicit customization metadata rather than inferred absence of template metadata.
- `custom-html-site-upload`: Successful upload SHALL create the mapping required for subsequent AI customization.
- `ai-site-customizer`: The customizer SHALL select template or uploaded-static execution paths from the persisted mapping.

## Impact

- **Upload endpoint**: persist or derive a customization mapping when creating a static site.
- **Site model/API**: expose customization mode and inventory eligibility without exposing file contents or secrets.
- **AI customizer**: separate template and uploaded-static routing before deterministic or LLM tool selection.
- **LLM inventory**: list only allowed HTML/CSS/JS files and omit template catalog data for uploaded sites.
- **Tests**: cover mapping creation, mode routing, inventory, fallback behavior and existing template compatibility.
