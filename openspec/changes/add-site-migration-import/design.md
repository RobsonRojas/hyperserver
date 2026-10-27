## Context

Sites are rendered by `ai-landing-engine/site_render.py` from a template plus a structured data object (`site_render.py instantiate`, `rerender`). The content editor (`content_api.py`) edits that data with optimistic versions, and the edge host (`edge-host/src/routes.h`) owns auth, ownership checks, and the site list. The edge already runs engine commands through `api::run_process` with fixed argv and payload on stdin. See proposal.md for motivation.

## Goals / Non-Goals

**Goals:**
- Turn a public page into a local site through the same data model the editor uses, so the result is editable without special cases.
- Make every fetch safe for an outbound request from our own host: no internal network access, bounded size and time, no credentials.
- Show the user what was mapped and what was dropped before anything is created.

**Non-Goals:**
- Pixel-accurate copies or arbitrary layouts. Only the template's structure is reproduced.
- Logged-in or paywalled sites, JavaScript-rendered single-page apps (the fetch sees the server HTML only; this is reported as "nothing usable" when empty).
- Copying images or binary assets in this change. Image references are reported as unmapped.
- Crawling more than the one page the user gives.

## Decisions

**Two-step API: preview, then create.** `POST /api/sites/import/preview` fetches and analyses and returns the mapping report with a short-lived preview token. `POST /api/sites/import` takes the token and the ownership statement and creates the site. Alternative: one call that creates directly. Rejected: the user must see what will be lost before anything is stored.

**Fetch lives in the edge, analysis in the engine.** The edge performs the network request because it already owns outbound-safety and rate-limit code paths; it passes the fetched body to the engine on stdin (`site_import.py preview`), the same pattern as `content_api.py apply`. Alternative: fetch inside Python. Rejected: the SSRF checks would then sit in the less-controlled process.

**SSRF protection.** Resolve the host once, reject any address in loopback, RFC1918, link-local, CGNAT, multicast, and the cloud metadata range, then connect to that checked address with the original Host header. Redirects are followed manually (at most 3), and each target goes through the same check. Only ports 80 and 443. Alternative: check the URL string only. Rejected: DNS rebinding and redirects bypass it.

**Limits.** Response body at most 2 MB, total time 10 s, `Accept: text/html`, identifying User-Agent, no cookies, no `Authorization` header forwarded. Rate limit per user using the existing token-bucket table with a key prefix `site-import:`.

**Mapping is deterministic, not LLM-based.** Extraction uses an HTML parser and fixed rules: `<title>`, first `h1`, `meta name=description`, the header or first nav links, colours from inline `style` and `<meta name="theme-color">`, and repeated card-like blocks as items. The LLM is not called, so the import works when `LLM_ENABLED=false`. Alternative: LLM extraction. Deferred: adds cost and nondeterminism; it can improve the mapping later behind the same preview.

**Template choice.** The analyser scores each template's fields against what was found and picks the best match; the chosen template is shown in the preview and can be changed before confirmation.

**Storage of the preview.** The preview (mapped data plus report) is kept in a row with a 30-minute expiry, owned by the requesting user. The raw HTML is not stored; only the mapped data is kept. This limits what is retained from the source site.

**Ownership record.** The confirmation writes an audit row (user, source host, timestamp, statement version) to the existing audit table, so the platform can show who imported what.

## Risks / Trade-offs

- [Copyright or consent misuse] → ownership statement required and recorded; ABUSE/compliance flow from `add-compliance-and-abuse` applies to imported sites like any other.
- [SSRF or DNS rebinding] → resolve-once, connect-to-checked-address, manual redirect checks, port allow-list; covered by tests with a local stub resolver.
- [Poor mapping on unusual layouts] → unmapped elements are listed; the user can edit the result. Acceptable for a first version.
- [Slow or hostile pages] → size and time caps; the engine call has its own timeout.
- [Resource use] → per-user rate limit; preview expiry bounds stored data.

## Migration Plan

Additive: new migration for the preview table and the audit kind, new endpoints, new UI option. No existing data changes. Rollback: disable the routes (return 404) and leave the table unused; no data removal is needed.

## Open Questions

- Whether the migrate option should be restricted to paid plans. This belongs to `add-billing-and-reseller` and can be decided there without changing the flow built here.
