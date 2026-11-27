## Purpose

Permitir que visitantes anexem arquivos aos formulários do CRM, com armazenamento cifrado e descarte junto com o registro.

## ADDED Requirements

### Requirement: Forms Accept File Fields
A CRM form SHALL support a field of type `file` with a configurable maximum number of files and size per file. The form SHALL be rendered so the browser sends files, and the submission SHALL be accepted as `multipart/form-data`.

#### Scenario: Valid submission with file
- **WHEN** a visitor submits the form with a permitted file within limits
- **THEN** the record is created and the file is stored attached to it

#### Scenario: Required file missing
- **WHEN** a file field marked required is submitted empty
- **THEN** the submission is rejected with a field error and no record is created

### Requirement: Uploads Are Validated By Content
The system SHALL accept only a closed list of file types and SHALL decide the type from the file content, ignoring the client-declared type and the extension. The system SHALL refuse a request above the configured size limit before reading it entirely, and SHALL NOT use the original file name as a storage path.

#### Scenario: Disguised executable
- **WHEN** a visitor uploads an executable renamed to `.pdf`
- **THEN** the submission is rejected and nothing is stored

#### Scenario: Oversized request
- **WHEN** the request body exceeds the limit
- **THEN** the system answers `413` and creates no record

### Requirement: Attachments Are Encrypted Per Site
The system SHALL store each file encrypted with the site's data key, bound to its record, so a file cannot be read from another record or another site, and SHALL NOT keep any file in clear text on disk.

#### Scenario: No clear text at rest
- **WHEN** the storage of a site with attachments is inspected directly
- **THEN** neither file contents nor original names appear in clear text

### Requirement: Only The Owner Downloads, As Attachment
The system SHALL let only the authenticated owner of the site (or an administrator) download a file, SHALL serve it as a download that browsers do not render or sniff, and SHALL log every download in the audit log without file contents.

#### Scenario: Other user denied
- **WHEN** a user who does not own the site requests a file
- **THEN** the system answers `404` and logs the denied attempt

#### Scenario: Owner downloads
- **WHEN** the owner requests a file of a record
- **THEN** the file is returned as an attachment and an audit entry is written

### Requirement: Attachments Follow The Record's Lifetime
The system SHALL delete a record's files whenever the record is deleted: by the owner, in bulk, by retention expiry, or by erasure of the site.

#### Scenario: Retention removes files
- **WHEN** a record expires by the form's retention period
- **THEN** its attachments are deleted in the same operation
