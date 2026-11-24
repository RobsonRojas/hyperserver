## 1. Static Site Customizer Core

- [x] 1.1 Detect uploaded static sites by the persisted `template_name == "custom"` marker before choosing customization behavior.
- [x] 1.2 Add static-file customization tools that can replace text and update allowed HTML, CSS and JavaScript files within `output/<domain>/`.
- [x] 1.3 Snapshot allowed uploaded files, apply changes, run `site_upload_validator.py`, and publish atomically only after successful validation.
- [x] 1.4 Return modified file names and a clear summary while preserving unrelated uploaded files and template customizer behavior.

## 2. API and Security Integration

- [x] 2.1 Route `/api/agent` through the uploaded-static branch while preserving owner/admin authorization checks.
- [x] 2.2 Reject unsafe or ambiguous static edits without replacing published files and return structured validation errors.
- [x] 2.3 Skip template re-rendering for uploaded static sites and refresh the rendered static output directly.

## 3. Admin Panel and Tests

- [x] 3.1 Keep the existing agent chat visible for uploaded static sites and reload the preview after successful edits.
- [x] 3.2 Add engine unit tests for text/style/script edits, rollback on validation failure and preservation of unrelated files.
- [x] 3.3 Add API end-to-end tests for owner and non-owner uploaded-site customization.
- [x] 3.4 Add browser coverage confirming the agent chat appears and updates an uploaded static site's preview.
