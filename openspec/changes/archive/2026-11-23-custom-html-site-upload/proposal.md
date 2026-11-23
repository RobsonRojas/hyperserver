## Why

Users who already have an established single-page design or customized static landing page (pure HTML, with optional CSS and JavaScript) currently have to either rely on pre-built templates or manually copy files into the server's filesystem. There is no first-class option in the panel's "Criar site" workflow to directly upload raw HTML/CSS/JS files and bind them to a custom domain.

Allowing raw user-uploaded code introduces security and operational risks if files contain malicious scripts (e.g. crypto miners, credential stealers, path traversal attacks, server injection, destructive payloads, or abusive redirection). We must enable self-contained static site uploads while rigorously validating and sanitizing uploaded contents before serving.

## What Changes

- **Site Creation with Raw Assets**: In the "Criar site" modal/dialog in `admin-panel`, add an option "Upload HTML/CSS/JS" alongside existing template options.
- **Custom Domain Binding During Creation**: Allow specifying the custom domain directly in the creation flow, immediately generating the required `_superserver.<domain>` TXT token and DNS instructions.
- **File Upload & Validation Endpoint**: Expose an authenticated endpoint (`POST /api/sites/upload`) accepting `index.html` (required), optional CSS, and optional JS files.
- **Security Inspection & Sanitization**: Inspect and validate uploaded HTML, CSS, and JS files against harmful patterns (path traversal, server-side template injection syntax, dangerous external payloads, excessive size limits, invalid MIME/encodings) before writing to the site output directory.
- **Edge Routing & Storage Integration**: Place verified assets in `ai-landing-engine/output/<domain>/` so the edge-host serves them transparently as a static tenant site.

## Capabilities

### New Capabilities
- `custom-html-site-upload`: Upload, validate, and publish static websites containing pure HTML, optional CSS, and optional JS, bound to a custom domain with automated safety checks against harmful actions.

### Modified Capabilities
- `sites-management`: Support creating a site via file upload package in addition to template instantiation, establishing domain reservation and output directory layout.

## Impact

- **Admin Panel UI** (`admin-panel/index.html`): "Criar site" modal expanded with an "Upload de HTML puro" tab/card, file dropzone (HTML, CSS, JS), custom domain input, and verification instructions.
- **Edge Host API** (`edge-host/src/routes.h`): New route `POST /api/sites/upload` for multipart or JSON payload file upload with authentication, rate limiting, and domain quota checks.
- **Security Validation Pipeline** (`ai-landing-engine/site_upload_validator.py` or C++ edge validator): Security checks enforcing strict size limits, sanitizing file paths, checking HTML structure, and blocking malicious/destructive script patterns.
- **Domain Verification Workflow**: Immediate creation and response with DNS TXT token for the custom domain.
