## Why

Users who already have a site elsewhere must rebuild it by hand to move it to the platform. A "Migrate site" button lets them paste the URL of the live site; the platform reads the page and creates an equivalent local site they can then edit with the content editor and the AI agent.

## What Changes

- Add a "Migrar site" action in the Create Site flow. The user enters the URL of an existing public site and an optional name.
- The edge fetches the page under strict limits (http/https only, public addresses only, size and time caps, no cookies or credentials sent).
- The engine analyses the fetched HTML and maps what it recognises (title, header/brand text, colours, navigation entries, headline and body text, catalogue-like items) onto the data of the closest template. Anything it cannot map is reported, not guessed.
- The result is a normal local site, generated from that template with the mapped data, listed in Sites and editable like any other site. Nothing from the source site is served by the platform, and the original URL is not proxied.
- The user sees a summary of what was mapped and what was left out before the site is created; creation happens only after confirmation.
- **BREAKING**: none. Existing create-from-template flow is unchanged.

## Capabilities

### New Capabilities
- `site-import`: fetching a public site by URL under safety limits, analysing it, mapping it onto a template's data, and creating a local site from the result with a mapping report.

### Modified Capabilities
- `sites-management`: the Create Site flow gains a "migrate from URL" option alongside template selection.

## Impact

- `edge-host/src/routes.h`: new endpoints `POST /api/sites/import/preview` (fetch and analyse, returns the mapping report) and `POST /api/sites/import` (create the site from a confirmed preview). Outbound fetch must reject private, loopback, link-local and metadata addresses, resolve once and connect to the checked address, and follow no more than a few redirects, each re-checked.
- `ai-landing-engine/`: new analyser module (HTML parsing, template mapping) invoked through the existing engine CLI pattern; reuses `site_render.py instantiate` and the content data model.
- `admin-panel/` and the Create Site UI: the migrate option and the preview/confirm step.
- Operations: outbound HTTP from the edge host is new; it is limited by a per-user rate limit and documented in the privacy notes (the fetched content is stored only in the user's own site).
- Legal: the user must confirm they own the source site or have permission to copy it; the confirmation is recorded with the import.
