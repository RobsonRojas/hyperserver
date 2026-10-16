## Context

The AI Landing Engine currently assembles a single static `index.html` from a validated JSON payload (`domain`, `seo`, `branding`, `sections`) and deploys it. There is no notion of reusable templates, multi-page navigation, catalogs, or post-generation editing. See `proposal.md` for motivation and the `specs/` deltas for the required behavior.

Constraints carried over from the existing system:
- The edge host serves files only; it must not run site-specific logic at request time.
- The engine runs externally and owns generation and deploy.
- Generated sites already use the `index.html` / `style.css` / `app.js` layout, so new templates should extend it rather than replace it.

## Goals / Non-Goals

**Goals:**
- Introduce a template catalog whose members are rendered by the server into static pages.
- Render every page, including one page per catalog item, on the server at generation time.
- Keep site configuration and catalog items embedded directly in the generated site's code.
- Provide a customization agent that applies natural-language commands as direct file edits and re-renders affected pages.

**Non-Goals:**
- Executing site code on the server at request time (no runtime SSR on the edge host).
- Adding a database or dynamic backend to generated sites.
- Building a visual/WYSIWYG editor UI (customization is command-driven).
- Supporting template authoring by end users (templates are maintained in-repo).

## Decisions

**Decision 1: Templates as source directories under `ai-landing-engine/templates/<name>/`**
- **Rationale:** Each template ships markup, styles and a render entry point. Instantiation copies the template, binds the domain and feeds the template's data into the renderer. Keeps the assembler simple and the edge host unchanged.
- **Alternatives:** Single parametrized generator (rejected: harder to let users and the AI customize freely and to keep templates independently editable); remote template registry (rejected as premature).

**Decision 2: Configuration and catalog items embedded inline in the generated site code**
- **Rationale:** The requirement is that settings and items live directly in the site's generated HTML/JS, not an external data store. A single embedded JavaScript object (rendered into the site's code) is valid JavaScript, readable/rewritable in place by the agent, and the source the renderer consumes.
- **Alternatives:** A separate `site-data.js` file (rejected by the user: data must be inline in the generated code); a database on the edge (rejected: violates the static-only constraint).

**Decision 3: Server-side rendering at generation time, emitted as static HTML**
- **Rationale:** The engine renders each page on the server during generation, so the delivered HTML already contains content, works without client-side JavaScript, and yields real, indexable URLs. This keeps the edge host static.
- **Alternatives:** Client-side rendering from data at load time (rejected: content absent from HTML, poorer SEO, and the user explicitly asked for server-side rendering); runtime SSR on the edge (rejected: conflicts with the static-only, low-memory edge host).

**Decision 4: One page per catalog item with its own URL**
- **Rationale:** Each item is rendered to its own HTML file (e.g. `/imovel/<id>`), giving stable, crawlable URLs and removing the need for client-side routing.
- **Alternatives:** Hash-based client routing (`#/item/<id>`, rejected: client-rendered, no real URL); query-string routing (rejected: same client-render drawbacks); a single dynamic route handled by the host (rejected: requires request-time logic on the edge).

**Decision 5: Customization agent applies direct, scoped edits and re-renders**
- **Rationale:** The agent operates on the instantiated site directory with read/write tools. For embedded data it prefers structured edits (one config field or one item's fields); for everything else it edits markup/styles/scripts freely. After a change it triggers a re-render of affected pages so the static output stays consistent with the embedded source. This satisfies the data-aware, free-form and re-render requirements while preserving unrelated content.
- **Alternatives:** LLM regenerates whole files (rejected: large diffs, high chance of losing unrelated content); editing only the rendered HTML without a re-render step (rejected: duplicated data across pages would drift).

**Decision 6: Agent lives in the AI Landing Engine**
- **Rationale:** The engine already owns generation and deploy; adding the agent there keeps one external component and lets the agent reuse the render and deploy paths. The edge host stays untouched.
- **Alternatives:** A separate service (rejected: extra operational surface with no near-term benefit).

## Risks / Trade-offs

- **Risk:** The embedded data or generated markup becomes duplicated across pages and drifts out of sync.
  - **Mitigation:** Treat the embedded data as the single source for the renderer and always re-render affected pages after a change rather than hand-editing rendered HTML.
- **Risk:** The LLM produces invalid JavaScript in the embedded data or breaks rendering.
  - **Mitigation:** Validate the embedded data parses and conforms to the expected shape after each edit, and re-render a smoke check before reporting success; abort and report on failure.
- **Risk:** Free-form code edits delete or corrupt unrelated content.
  - **Mitigation:** Default to scoped/targeted edits and require the change summary; keep the previous file contents available to roll back a single applied change.
- **Risk:** Regenerating many item pages is slower as catalogs grow.
  - **Mitigation:** Re-render only the pages affected by a change; batch and parallelize rendering.

## Migration Plan

- Additive: new `templates/` directory, embedded-data contract, server-side renderer and agent module.
- Existing single-page generated sites remain valid; they simply have no catalog pages.
- Rollback is removing the new template/renderer/agent code paths; no data migrations are required.
