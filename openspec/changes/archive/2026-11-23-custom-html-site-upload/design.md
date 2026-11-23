## Context

See `proposal.md` for motivation and background.
Currently, `edge-host` routes requests based on `Host` headers and serves files from `ai-landing-engine/output/<domain>/`. Sites are ordinarily created by instantiating template projects through `site_render.py` or through the site migration flow (`site_import.py`). The admin panel (`admin-panel/index.html`) provides buttons for creating sites, but has no option to directly upload user-provided HTML, CSS, and JS files.

## Goals / Non-Goals

**Goals:**
- Provide an upload flow in the UI allowing the user to select or drop an `index.html` file, with optional `.css` and `.js` files.
- Enable users to define their custom domain up front and automatically initiate the `domain_verify` workflow (`_superserver.<domain>` TXT token generation).
- Perform server-side validation on uploaded files to detect and reject:
  - File traversal sequences (e.g., `../`, path separators in filenames).
  - Malicious / dangerous payloads (cryptomining scripts like CoinHive, attempts at server-side includes or template tags, iframe phishing kits).
  - Invalid encodings or files exceeding strict size quotas (max 2MB per file, max 5MB total).
- Store verified files in `ai-landing-engine/output/<domain>/` so the `edge-host` can serve them directly as static assets.

**Non-Goals:**
- Running server-side scripts (PHP, Node, Python, Ruby, CGI): only static HTML, CSS, JS, and image assets are served.
- Zip archive decompression on the server for full multi-page arbitrary hierarchies (focused on single landing page `index.html` + companion `.css` / `.js` assets).
- AI agent re-rendering for uploaded raw HTML (the user manages their raw HTML directly).

## Decisions

### Decision 1: Multipart or JSON-encoded payload for `POST /api/sites/upload`
- **Chosen Option**: JSON payload with Base64-encoded or raw UTF-8 string file contents (`{"name": "...", "domain": "...", "files": [{"path": "index.html", "content": "..."}]}`).
- **Rationale**: The existing `edge-host` HTTP parser parses JSON bodies natively across all administrative and site mutation routes (`handle_create_site`, `handle_content_save`). Using JSON avoids adding complex multipart/form-data boundary parsing dependencies to C++ or relying on extra streaming helpers.
- **Alternatives Considered**: `multipart/form-data`: more traditional for file uploads, but requires full MIME multipart parsing in `edge-host`'s lightweight custom HTTP stack.

### Decision 2: File Validation and Threat Detection Engine
- **Chosen Option**: Hybrid C++ / Python validation script or dedicated C++ security scanner (`site_upload_validator`).
- **Validation Rules**:
  1. **Structure**: Exactly one `index.html` must be present at root. Allowed companion files must match whitelist extensions: `.css`, `.js`, `.png`, `.jpg`, `.jpeg`, `.svg`, `.webp`, `.ico`.
  2. **Path Sanitization**: Filenames must be flat or relative to allowed subfolders (`assets/`), containing only `[a-zA-Z0-9._-]`. No `..` or absolute `/` paths.
  3. **Content Scanning**:
     - Reject known cryptomining signatures (`coinhive`, `cryptoloot`, `webmine`).
     - Reject server-side code execution tokens (`<?php`, `<%`, `{{`, `{%`).
     - Reject attempts to read local browser credentials or abuse sensitive browser APIs where disallowed.
     - Enforce clean UTF-8 text encoding for HTML, CSS, and JS.
- **Rationale**: Defends against common web attacks and prevents uploaded files from compromising visitors or degrading server reputation.

### Decision 3: Automatic Domain Reservation and Binding
- **Chosen Option**: When a custom domain is specified in the upload payload, validate the domain format, ensure it is available, create the `UserSite` record with `custom` template tag, and invoke the existing domain reservation logic (`POST /api/domains`).
- **Rationale**: Eliminates the 2-step manual process for users who already have their custom domain ready, immediately returning the DNS TXT record token.

## Risks / Trade-offs

- **[Risk] Client-side JavaScript could attempt XSS against users visiting the site.**
  → Mitigation: Tenant sites are served under their own isolated domain or tenant origin. In addition, the edge host enforces strict tenant boundary headers and prevents cross-site cookie leakage.
- **[Risk] Heavy uploads could consume memory in edge-host.**
  → Mitigation: Enforce strict payload body limit in `edge-host` (max 5MB for upload requests) before parsing JSON.
- **[Risk] Overly aggressive content filter might reject legitimate JS libraries.**
  → Mitigation: Focus the threat scanner on high-confidence malicious signatures (cryptominers, known malicious domains, path traversal, server execution tags) rather than generic JavaScript expressions.
