## Context

See `proposal.md - Why`. Current state:

- A site is a `user_sites` row with a generated `domain` (slug + `-u<user_id>`), served both by
  path (`/site/<domain>/...`) and by Host (`Host` → `output/<host>/...`).
- There is no table, endpoint or UI for user-supplied domains, and `main.cpp` has a hard-coded
  `domain_routing_table` used by an unused `handle_sni` stub.
- The edge already opens a SQLite connection per request, so a registry lookup in the request
  path is cheap.

## Goals / Non-Goals

**Goals:**
- Let an owner bind a custom domain/subdomain to their site and see DNS instructions.
- Resolve a bound domain by `Host` to the owner's generated output.
- Keep generated domains and the path-based `/site/<domain>/...` view working unchanged.

**Non-Goals:**
- Automated DNS/TXT ownership verification and certificate issuance (covered elsewhere).
- IDN/punycode handling.
- Wildcard domains.

## Decisions

**A dedicated `custom_domains` table.** Columns `id`, `user_id`, `site_id`, `domain`
(unique), `created_at`. A unique index on `domain` is the source of truth for uniqueness,
backed by an application-level check that returns `409`. Alternative rejected: reusing the
generated `user_sites.domain` (that is platform-issued, not user-chosen).

**REST endpoints under `/api/domains`.** `GET` lists the caller's bindings, `POST` creates one
for a site the caller owns, `DELETE /api/domains/{domain}` removes one. Domains are normalized
to lower case and validated with the existing `valid_domain`; a domain must contain a dot.
Alternative rejected: nesting under `/api/sites/{domain}/domains` (more path parsing for little
gain).

**Host routing consults the registry first.** In `main.cpp`, before falling back to
`output/<host>`, look the `Host` up in `custom_domains` and, if found, serve
`output/<bound site's generated domain>`. Unknown hosts still return `404`. This preserves the
existing filesystem behavior for generated domains.

**DNS instructions from configuration.** The target address comes from an environment value
(`EDGE_PUBLIC_IP` for the A record, `EDGE_PUBLIC_HOST` for the CNAME). Subdomain vs root is
decided by label count (two labels → A record, more → CNAME), documented as a heuristic.

## Risks / Trade-offs

- [Label-count heuristic misclassifies some domains] → always show both the A and CNAME options
  in the instructions, as the existing spec already allows.
- [No ownership verification of the DNS record] → a user could bind a domain they do not
  control; acceptable for this change, flagged as a follow-up (verification is a separate
  capability).
- [Registry lookup adds a query per Host-based request] → covered by the SQLite index on
  `domain`; acceptable at current scale.

## Migration Plan

1. Add migration `010_create_custom_domains.sql` with the table and unique index on `domain`.
2. Deploy the binary; existing sites and generated domains are unaffected.
3. Rollback: revert the binary; the extra table is inert to the old code.

## Open Questions

None.
