## 1. Backend: Upload Validation & Security Verification

- [ ] 1.1 Implement static file validator (`site_upload_validator.py` or within `edge-host`) to enforce required `index.html`, permitted file extensions (`.html`, `.css`, `.js`), path traversal checks (`..`), and file size limits (max 2MB per file, 5MB total).
- [ ] 1.2 Add threat inspection rules rejecting known malicious signatures (cryptominers, server execution markers `<?php`, `<%`, `{{`, and dangerous external redirects).
- [ ] 1.3 Add unit and integration tests for upload validation covering valid files, malicious scripts, and oversized/invalid structures.

## 2. Edge Host API: Upload Endpoint & Domain Binding

- [ ] 2.1 Add `POST /api/sites/upload` route in `edge-host/src/routes.h` handling authenticated site creation via uploaded files.
- [ ] 2.2 Wire upload handler to run the security validator and persist sanitized files to `ai-landing-engine/output/<domain>/`.
- [ ] 2.3 Integrate custom domain binding into the upload handler, creating a pending domain record and returning the DNS TXT token (`_superserver.<domain>`) in the response.
- [ ] 2.4 Add endpoint tests for `POST /api/sites/upload` covering success flows, validation failures, and domain conflict handling.

## 3. Frontend: Admin Panel Upload Interface

- [ ] 3.1 Update the "Criar site" modal in `admin-panel/index.html` to add an "Upload HTML" option alongside templates and URL migration.
- [ ] 3.2 Implement file picker and drag-and-drop zone accepting `index.html` (mandatory), optional `.css`, and optional `.js` files.
- [ ] 3.3 Add custom domain input field to the upload form with real-time format validation.
- [ ] 3.4 Wire the form submission to `POST /api/sites/upload` and display a clear confirmation view showing the generated DNS TXT verification token and server IP.
