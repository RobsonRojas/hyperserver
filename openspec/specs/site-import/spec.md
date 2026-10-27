# site-import Specification

## Purpose
Lets a user create a local site from the public website they already have, by giving its URL. The platform reads the page, maps what it can onto a template, reports what it could not map, and creates an ordinary editable site only after the user confirms.
## Requirements
### Requirement: Fetch Public Page Under Safety Limits
The system SHALL fetch the page at a user-supplied URL only when the URL uses http or https, its host resolves only to public addresses, and the response stays within size and time limits. The system SHALL NOT send cookies or credentials and SHALL NOT follow redirects to non-public addresses.

#### Scenario: Public page is fetched
- **WHEN** an authenticated user submits the URL of a reachable public page
- **THEN** the system fetches the page and proceeds to analysis

#### Scenario: Private address is refused
- **WHEN** the URL resolves to a loopback, private, link-local or metadata address
- **THEN** the system refuses the request with an error and fetches nothing

#### Scenario: Non-web scheme is refused
- **WHEN** the URL uses a scheme other than http or https
- **THEN** the system refuses the request with a validation error

#### Scenario: Oversized or slow page is refused
- **WHEN** the response exceeds the size limit or does not complete within the time limit
- **THEN** the system stops the fetch and reports that the page could not be imported

### Requirement: Analyse And Map Content To A Template
The system SHALL extract the title, brand or header text, colours, navigation entries, headline and body text, and catalogue-like items from the fetched page, and SHALL map them onto the data of one template. The system SHALL NOT invent content for fields the page does not provide, and SHALL list every extracted element it could not map.

#### Scenario: Mapped content
- **WHEN** the analysis completes
- **THEN** the system returns a preview with the chosen template, the mapped fields, and the list of unmapped elements

#### Scenario: Page with no usable text
- **WHEN** the page contains no extractable text or structure
- **THEN** the system reports that nothing could be imported and creates nothing

### Requirement: Confirm Before Creating
The system SHALL create a local site from an import only after the user confirms the preview, and SHALL record that the user confirmed they own the source site or have permission to copy it.

#### Scenario: Confirmed import creates a site
- **WHEN** the user confirms a preview with the ownership statement
- **THEN** the system creates a local site from the mapped data and lists it among the user's sites

#### Scenario: Unconfirmed preview creates nothing
- **WHEN** the user leaves the preview without confirming
- **THEN** no site is created and the fetched content is discarded

#### Scenario: Missing ownership statement
- **WHEN** the user confirms without the ownership statement
- **THEN** the system refuses the import with a validation error

### Requirement: Imported Site Is Ordinary And Self-Contained
The created site SHALL be an ordinary local site, editable with the content editor and the AI agent. The platform SHALL NOT proxy, mirror or serve the source page, and the source URL SHALL NOT be used by the site after creation.

#### Scenario: Edit after import
- **WHEN** the imported site is opened
- **THEN** the content editor and the AI agent work on it like any other site

#### Scenario: No proxying
- **WHEN** a visitor requests the imported site
- **THEN** the platform serves the locally generated pages and makes no request to the source URL

### Requirement: Import Rate Limit
The system SHALL limit how many fetches a user can request in a time window, and SHALL answer requests above the limit with a rate-limit response.

#### Scenario: Limit reached
- **WHEN** a user exceeds the import fetch limit within the window
- **THEN** the system answers with a rate-limit response and fetches nothing

