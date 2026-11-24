## Context

Caddy issues certificates on demand only if `/internal/tls-ask` approves the host, and the edge routes a host by exact match on `custom_domains.domain`. See proposal.md - Why.

## Goals / Non-Goals

**Goals:** `www` works by default for every custom domain, with no schema change.
**Non-Goals:** redirecting www to apex (or the reverse); aliases other than `www`; platform subdomains.

## Decisions

- **Alias by lookup, not by stored row.** `domain_verify::www_alias_apex(host)` maps `www.x.y` to `x.y`; when no binding matches the host, the apex binding is used. Alternative: insert a second `custom_domains` row per domain; rejected as it needs a migration, backfill, and counts against plan limits.
- **Same lookup in three places:** `tls_ask_allowed`, site routing in `main.cpp`, and `host_serves_own_site` in `growth.h`.
- **Verification inherited** from the apex, so no extra TXT record.
- **www-check looks at DNS only** (`getaddrinfo`, A record versus `EDGE_PUBLIC_IP`); the certificate is issued on the first HTTPS request.

## Risks / Trade-offs

- `getaddrinfo` has no own timeout → relies on resolver defaults; rate limit per domain bounds abuse.
- CNAME-only setups are compared by resolved IP, so a mismatch with `EDGE_PUBLIC_IP` reports `wrong_target`.

## Migration Plan

Deploy the new `edge_host`; existing bindings get `www` immediately. Rollback: redeploy the previous binary.
