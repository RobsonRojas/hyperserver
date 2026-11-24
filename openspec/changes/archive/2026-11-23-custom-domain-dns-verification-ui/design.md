## Context

See proposal.md for motivation. The Edge Host already exposes custom-domain bindings through `GET /api/domains`, already returns the exact TXT token and target configuration, and already provides `POST /api/domains/{domain}/verify`. The panel currently displays only generic A/CNAME guidance and no per-domain verification button or status.

## Goals / Non-Goals

**Goals:**
- Render every configured custom domain with exact TXT, A and CNAME instructions in one compact panel section.
- Surface pending, verified and failed states with a clear button to request verification.
- Reload domain data after binding, removal or verification and show machine-readable API outcomes as understandable Portuguese feedback.
- Keep platform-controlled subdomains free of custom DNS instructions.

**Non-Goals:**
- Change DNS verification lookup semantics or token generation.
- Add automatic periodic browser checks or polling.
- Introduce DNS provider integrations or provider-specific configuration APIs.
- Add a separate verification endpoint.

## Decisions

### Decision 1: Use the existing domain response payload directly
- **Chosen Option**: The panel will consume `domains[].verification.record.name/value/type` and `dns.a_record/cname` from `GET /api/domains`.
- **Rationale**: These fields already represent the exact server-controlled values and avoid duplicating DNS logic in Vue.
- **Alternatives Considered**: Derive TXT names and addresses in JavaScript. This is less reliable and may diverge from the Edge Host.

### Decision 2: Represent one DNS record group per domain
- **Chosen Option**: Render each binding as a named block containing status, TXT record, access record and verification/removal actions.
- **Rationale**: Domains can differ by type and status; grouping prevents instructions from becoming ambiguous.
- **Alternatives Considered**: One shared instruction block for all domains. This would hide exact host names and per-domain tokens.

### Decision 3: Trigger verification with existing POST route
- **Chosen Option**: Call `POST /api/domains/{encodeURIComponent(domain)}/verify`, then reload `/api/domains` and show `result`/`status` feedback.
- **Rationale**: The route already enforces ownership, rate limits and the DNS lookup state machine.
- **Alternatives Considered**: Implementing browser-side DNS lookup. Browsers cannot safely or reliably resolve TXT records for this purpose.

### Decision 4: Copy values through clipboard controls
- **Chosen Option**: Provide copy buttons for TXT host, TXT value and A/CNAME targets while retaining visible text fallbacks.
- **Rationale**: Exact DNS values are long and prone to copy/transcription errors.
- **Alternatives Considered**: Text-only instructions. The request explicitly benefits from direct, usable controls, but copy support is additive rather than protocol-related.

## Risks / Trade-offs

- **[Risk] DNS propagation may delay verification.** → Mitigation: show pending status and allow reattempt subject to server rate limiting.
- **[Risk] Clipboard access may be unavailable or denied.** → Mitigation: keep values visible and use `navigator.clipboard` only with a manual fallback.
- **[Risk] Root and subdomain routing instructions differ.** → Mitigation: label the access record explicitly and omit records for platform subdomains.
- **[Risk] Verifying an already verified domain can refresh state unexpectedly.** → Mitigation: use the existing endpoint and expose the returned status without changing domain routing logic.

## Migration Plan

No database or API migration is required. Deploy the panel change after the existing domain endpoints are available. Rollback consists of reverting the UI section; server verification behavior remains unchanged.
