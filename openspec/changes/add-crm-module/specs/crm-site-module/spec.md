## ADDED Requirements

### Requirement: Per-Site CRM Enablement
The system SHALL let the owner of a site enable or disable the CRM module when creating the site and when editing it. A site SHALL have the CRM disabled by default. Only the owner of the site or an administrator SHALL change the setting, and every change SHALL be recorded in the CRM audit log. Disabling the CRM SHALL stop the generated site from rendering CRM forms and SHALL make the ingestion endpoint reject submissions for that site, and SHALL NOT delete stored records.

#### Scenario: Owner enables the CRM on creation
- **WHEN** an owner creates a site and chooses to enable the CRM
- **THEN** the site has the CRM enabled and the owner can create a form for it

#### Scenario: Owner enables the CRM on an existing site
- **WHEN** an owner edits a site and enables the CRM
- **THEN** the setting is saved and the change is recorded in the audit log

#### Scenario: Disabling keeps the records
- **WHEN** an owner disables the CRM of a site that has records
- **THEN** the site stops rendering and accepting CRM forms and the records remain available for the owner to read, export and delete

#### Scenario: Another owner cannot change the setting
- **WHEN** a user who does not own the site tries to enable or disable its CRM
- **THEN** the system answers as if the site did not exist and changes nothing

### Requirement: CRM Plan Entitlement
The system SHALL treat the CRM as a plan feature named `crm`. A site owner whose plan does not include the feature SHALL NOT be able to enable the CRM or create forms, and SHALL receive an error that names the plan limitation. Existing records SHALL remain readable and deletable after a plan change.

#### Scenario: Plan without the feature
- **WHEN** an owner whose plan lacks the `crm` feature tries to enable the CRM
- **THEN** the system rejects the request with `403 Forbidden` and a message that the plan does not include the CRM

#### Scenario: Downgrade keeps access to the data
- **WHEN** an owner loses the `crm` feature after having records
- **THEN** new submissions are rejected and the owner can still list, export and delete the existing records

### Requirement: Form Template Catalog
The system SHALL provide a catalog of CRM form templates, at minimum contact, quote request, appointment, newsletter and support request. Each template SHALL define its fields with type, label, validation limits and required flag, a default consent text and a default retention period. Creating a form SHALL start from a template and the template itself SHALL NOT change when a form derived from it is customized.

#### Scenario: Owner starts from a template
- **WHEN** an owner creates a form choosing the quote request template
- **THEN** the new form contains the fields, consent text and retention of that template

#### Scenario: Customizing a form leaves the template intact
- **WHEN** an owner adds a field to a form created from a template
- **THEN** the template in the catalog and the forms of other sites are unchanged

### Requirement: Form Customization
The system SHALL let the owner customize a form: add, remove, reorder and relabel fields, mark fields required, choose among the supported field types (text, long text, e-mail, phone, number, date, single choice, multiple choice, consent checkbox), define the options of choice fields, set the consent text, the success message, an optional redirect to a page of the same site, the retention period and the notification address. The system SHALL validate the definition, SHALL limit the number of fields, the length of labels and options, SHALL reject duplicate field keys and SHALL reject any definition that introduces markup, script or a redirect outside the site. Each saved definition SHALL receive a new version number, and every record SHALL keep the number of the form version it was submitted with. Pages published with the previous version SHALL keep working for a grace period of seven days.

#### Scenario: Valid customization is saved
- **WHEN** the owner saves a form with valid fields, labels and options
- **THEN** the form is stored with a new version and the next render of the site shows it

#### Scenario: Invalid definition is rejected
- **WHEN** the owner submits a definition with duplicate field keys, too many fields or a label containing markup
- **THEN** the system rejects it with the reasons and keeps the previous version

#### Scenario: Redirect outside the site is rejected
- **WHEN** the owner sets a redirect that points to another host
- **THEN** the system rejects the definition

#### Scenario: Old records keep their form version
- **WHEN** the owner changes a form after it received records
- **THEN** earlier records keep the version they were submitted with and remain readable

### Requirement: Owner Isolation of Forms
The system SHALL show and allow changes to forms only for the sites owned by the authenticated user. An administrator SHALL see and change the forms of every site. Requests for a form or a site that the user may not access SHALL receive the same response as for one that does not exist.

#### Scenario: Owner lists only their forms
- **WHEN** an owner lists CRM forms
- **THEN** the result contains only forms of the sites that user owns

#### Scenario: Foreign form id is not disclosed
- **WHEN** an owner requests a form of a site owned by someone else
- **THEN** the answer is `404 Not Found`, identical to the answer for a form that does not exist

### Requirement: Generated Site Form Rendering
The generated site SHALL render each published CRM form on the page the owner chose, with visible labels, field-level error messages, a consent control, a honeypot field and a signed token, using only first-party markup. The page SHALL NOT render a form when the CRM is disabled, the plan lacks the feature, or the form is unpublished. The page SHALL work without JavaScript, and when script is present it SHALL only enhance the form (inline error display). The form SHALL be responsive and accessible.

#### Scenario: Form renders when enabled and published
- **WHEN** a site has the CRM enabled and a published form
- **THEN** the page contains the form with labels, a consent control and the signed token

#### Scenario: Form absent when disabled
- **WHEN** the CRM of the site is disabled
- **THEN** the page contains no CRM form and advertises no submission endpoint

#### Scenario: Works without script
- **WHEN** a visitor submits the form with JavaScript disabled
- **THEN** the submission is accepted by the endpoint and the visitor sees the success or error page
