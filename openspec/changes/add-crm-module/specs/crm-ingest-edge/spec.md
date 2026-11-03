## ADDED Requirements

### Requirement: Public Ingestion Endpoint
The edge SHALL expose `POST /crm/{host}/{form_id}` as the only public way to create CRM records. The endpoint SHALL accept `application/x-www-form-urlencoded` and `application/json`, SHALL enforce a maximum body size and a maximum number of fields, and SHALL answer `415` for other content types and `413` for oversized bodies before parsing them. A successful submission SHALL return a non-identifying `202 Accepted` and SHALL NOT echo any submitted data.

#### Scenario: Valid submission is accepted
- **WHEN** a visitor submits a valid form of a site with the CRM enabled
- **THEN** the record is stored encrypted in the database of that site and the response contains no personal data

#### Scenario: Unsupported content type
- **WHEN** a submission arrives as `text/plain`
- **THEN** the endpoint answers `415 Unsupported Media Type` and stores nothing

#### Scenario: Oversized body
- **WHEN** a submission exceeds the body limit
- **THEN** the endpoint answers `413 Payload Too Large` without parsing it and stores nothing

### Requirement: Origin and Ownership Validation
The edge SHALL verify, before storing anything, that the form belongs to the site named in the request, that the site exists, is active, not suspended and has the CRM enabled, that the owner's plan includes the feature, and that the request comes from the site itself: the `Origin` header, or the `Referer` when `Origin` is absent, SHALL match the site's domain or one of its verified custom domains. A submission without a matching origin SHALL be rejected. Every rejection of identity, ownership or state SHALL return the same `404 Not Found` body, so the response does not reveal whether a host, a form or a site exists.

#### Scenario: Matching origin is accepted
- **WHEN** the `Origin` of the request is the site's own domain
- **THEN** validation continues

#### Scenario: Verified custom domain is accepted
- **WHEN** the `Origin` is a custom domain already verified for the site
- **THEN** validation continues

#### Scenario: Foreign origin is rejected
- **WHEN** the `Origin` is a page of another host
- **THEN** the endpoint answers `404 Not Found` and stores nothing

#### Scenario: Form of another site
- **WHEN** a request names a form id that belongs to a different site than the host in the path
- **THEN** the endpoint answers `404 Not Found`, identical to the answer for an unknown form

#### Scenario: Suspended site or disabled CRM
- **WHEN** the site is suspended or has the CRM disabled
- **THEN** the endpoint answers the same `404 Not Found` and stores nothing

#### Scenario: Plan without the feature
- **WHEN** the owner's plan no longer includes the `crm` feature
- **THEN** the endpoint answers the same `404 Not Found`

### Requirement: Schema Validation of Submitted Data
The edge SHALL validate the submission against the current published definition of the form: unknown fields SHALL be rejected, required fields SHALL be present, each value SHALL satisfy the type and the limits of its field (length, format, numeric range, date validity, membership in the options of a choice field), control characters SHALL be rejected, and the consent field SHALL be present and accepted. Validation errors SHALL be reported per field with `422 Unprocessable Entity`, without storing anything.

#### Scenario: Unknown field
- **WHEN** a submission contains a field that is not in the form definition
- **THEN** the endpoint answers `422` naming the field and stores nothing

#### Scenario: Choice outside the options
- **WHEN** a single-choice field receives a value that is not one of its options
- **THEN** the endpoint answers `422` for that field

#### Scenario: Missing consent
- **WHEN** the consent control is not accepted
- **THEN** the endpoint answers `422` and stores nothing

#### Scenario: Field errors are reported together
- **WHEN** several fields are invalid
- **THEN** the response lists every invalid field

### Requirement: Signed Form Token
Each rendered form SHALL carry a token signed with a key derived from the platform secret that binds the host, the form id, the form version and the render time. The edge SHALL reject tokens with a bad signature, issued for another host or form, issued for a form version that is no longer accepted, or younger than the minimum completion time. Because published sites are static pages shared by every visitor, the token proves that the page was served by the platform and is not single-use; replay is limited instead by recognizing a repeated submission: an identical submission (same token and same content) received again within a window SHALL be answered as a success and SHALL NOT create a second record. The memory of recent submissions SHALL hold only digests, never submitted values, and SHALL be pruned by a periodic job.

#### Scenario: Repeated submission
- **WHEN** the same token and the same content are submitted twice within the window
- **THEN** the second answer is a success and only one record exists

#### Scenario: Token for another form
- **WHEN** a token issued for one form is used on another form or host
- **THEN** the submission is rejected

#### Scenario: Submission too fast
- **WHEN** a submission arrives before the minimum completion time
- **THEN** it is rejected without storing a record

#### Scenario: Tampered token
- **WHEN** the signature of the token does not verify
- **THEN** the submission is rejected

#### Scenario: Old form version
- **WHEN** a token was issued for a form version the owner has replaced and the grace period has ended
- **THEN** the submission is rejected with a message that asks the visitor to reload the page

### Requirement: Abuse Protection
The edge SHALL apply, in this order and before any database write, a honeypot check, per-client and per-site and per-form rate limits that use the shared rate table, a limit on the daily number of records per site, and a limit of concurrent writes per site. A honeypot submission SHALL be answered as a success and stored nowhere. A rate-limited request SHALL receive `429 Too Many Requests` with `Retry-After`. When a site database cannot take more writes now, the edge SHALL answer `503 Service Unavailable` with `Retry-After` and SHALL NOT lose or duplicate a record that it had already accepted.

#### Scenario: Honeypot
- **WHEN** a bot fills the hidden field
- **THEN** the response looks like a success and no record exists

#### Scenario: Per-client rate limit
- **WHEN** one client exceeds the submission rate for a site
- **THEN** the endpoint answers `429` with `Retry-After`

#### Scenario: Daily site quota
- **WHEN** a site reaches its daily record quota
- **THEN** further submissions are rejected with `429` until the next day

#### Scenario: Overloaded site database
- **WHEN** the database of a site stays locked beyond the wait limit
- **THEN** the endpoint answers `503` with `Retry-After` and no partial record remains

### Requirement: Parallel Per-Site Storage
The edge SHALL process submissions in parallel across its worker processes and SHALL write each accepted record to the database that belongs to the destination site, determined only from the validated site identity and never from a value supplied in the body. Writes for different sites SHALL NOT wait on each other. Each record write SHALL be atomic and SHALL include the record, its blind indexes and its audit entry in one transaction per database or an equivalent ordering that never leaves a record without its audit entry.

#### Scenario: Record goes to its site
- **WHEN** two sites receive submissions at the same time
- **THEN** each record is stored in the database of its own site and neither appears in the other

#### Scenario: Body cannot redirect storage
- **WHEN** a submission contains a field naming another site or database
- **THEN** the field is rejected as unknown and the record is stored, if valid, only in the destination site's database

#### Scenario: Concurrent load
- **WHEN** many submissions for different sites arrive concurrently
- **THEN** all valid ones are stored and none is lost or duplicated

### Requirement: Transport and Response Hardening
The endpoint SHALL answer only over the platform's TLS terminated hosts, SHALL send `Cache-Control: no-store`, `X-Content-Type-Options: nosniff` and a restrictive `Content-Security-Policy`, SHALL NOT allow cross-origin requests from hosts other than the site itself (no wildcard CORS), SHALL NOT answer a cross-origin preflight with allow headers (the form is same-origin, so none is needed), and SHALL NOT write submitted values to access logs, error logs or metrics. Metrics SHALL carry only counts by outcome class.

#### Scenario: No wildcard CORS
- **WHEN** a page of another host sends a cross-origin request
- **THEN** the response grants no cross-origin access

#### Scenario: No personal data in logs
- **WHEN** submissions are accepted or rejected
- **THEN** access logs, error logs and metrics contain no submitted value

#### Scenario: Responses are not cached
- **WHEN** the endpoint answers any request
- **THEN** the response carries `Cache-Control: no-store`

### Requirement: Rollback Switch
The edge SHALL accept submissions only while `CRM_ENABLED` is not set to false and while the master key is valid. With the switch off or the key missing, the endpoint SHALL answer `404 Not Found`, the rest of the platform SHALL keep working and no record SHALL be written in clear text.

#### Scenario: Switch off
- **WHEN** `CRM_ENABLED` is false
- **THEN** every submission is answered `404 Not Found` and nothing is stored

#### Scenario: Missing key
- **WHEN** the master key is absent or malformed
- **THEN** the CRM refuses to start, reports the reason once at startup and the rest of the platform starts normally
