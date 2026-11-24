# custom-html-site-upload Specification

## Purpose

Provides a secure mechanism for users to upload pure HTML, optional CSS, and optional JavaScript files to create a static site bound to a custom domain, with validation against harmful content.

## Requirements

### Requirement: Static File Upload Option in Create Site Flow
The system SHALL provide an "Upload HTML" option in the site creation flow alongside template selection and migration. After successful validation and publication, an uploaded site SHALL receive an uploaded-static customization mapping and become available to the AI customizer.

#### Scenario: User selects upload option
- **WHEN** user opens the "Criar site" interface
- **THEN** an option to upload custom HTML files with optional CSS and JavaScript is displayed

#### Scenario: Uploaded site opens with AI customization
- **WHEN** an uploaded static site is successfully created
- **THEN** the site view and agent interface are available to its owner and the site exposes uploaded-static customization mode for subsequent natural-language edits

### Requirement: File Validation and Malicious Content Detection
The system SHALL inspect all uploaded files (`.html`, `.css`, `.js`) and reject files that contain malicious patterns, server-side code execution attempts, path traversal, or exceed file size limits.

#### Scenario: Valid HTML and assets upload
- **WHEN** user uploads a valid `index.html` (under 2MB) and optional valid `.css` / `.js` files (each under 2MB) without forbidden patterns
- **THEN** the system accepts the upload, writes the files to the site storage, and marks the site as created

#### Scenario: Malicious or harmful script pattern rejected
- **WHEN** an uploaded file contains harmful payloads (e.g., attempts to execute shell commands, server-side template tags, cryptocurrency miners, or path traversal sequences like `../`)
- **THEN** the system rejects the upload with HTTP 400 Bad Request, reports the specific validation error, and does not save the files

#### Scenario: Missing required index.html
- **WHEN** user submits an upload package without an `index.html` file
- **THEN** the system returns HTTP 400 Bad Request stating that `index.html` is required

### Requirement: Immediate Custom Domain Binding and DNS Verification Token
The system SHALL allow specifying a custom domain during the upload flow, immediately creating the domain binding in pending status and returning the required DNS TXT verification token.

#### Scenario: Domain binding during upload
- **WHEN** user submits the uploaded files along with a desired custom domain
- **THEN** the system reserves the site under the domain, creates a pending custom domain record, and returns the `_superserver.<domain>` TXT token and target server IP for DNS configuration
