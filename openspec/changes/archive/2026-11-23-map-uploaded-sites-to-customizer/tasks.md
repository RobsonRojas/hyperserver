## 1. Mapping and API

- [x] 1.1 Normalize uploaded-static and template customization modes from site metadata.
- [x] 1.2 Expose `customization_mode` additively in site/API responses.
- [x] 1.3 Ensure successful uploaded-site creation includes uploaded-static mapping.
- [x] 1.4 Add safe fallback mapping for existing uploaded sites without normalized metadata.

## 2. Customizer Routing and Inventory

- [x] 2.1 Route `/api/agent` using the explicit mapping before template or static tool selection.
- [x] 2.2 Build uploaded-static LLM inventory from allowed HTML/CSS/JS files only.
- [x] 2.3 Prevent uploaded-static sites from receiving template structured-data tools.
- [x] 2.4 Preserve existing template routing and re-render behavior.

## 3. Tests and Verification

- [x] 3.1 Add unit tests for mapping normalization and legacy fallback.
- [x] 3.2 Add inventory tests for allowed static files and unsupported-file exclusion.
- [x] 3.3 Add API tests for uploaded-static and template routing.
- [x] 3.4 Add browser coverage confirming uploaded sites expose the agent using the mapped mode.
