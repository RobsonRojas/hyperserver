## Why

The synced `custom-domain` specification requires a user panel to bind a custom domain or
subdomain to a landing page and to show DNS instructions, but no such feature exists: sites get
a generated `domain` and there is no API, UI or stored registry for user-supplied domains, and
the edge only routes by generated directory name. Users cannot host a site on their own domain,
which is a core promise of the platform.

## What Changes

- Add a **custom domain registry** that binds a user-supplied domain or subdomain to one of the
  user's sites, with per-domain uniqueness and ownership checks.
- Add **panel UI and API** to add, list and remove a domain for a site.
- Show **DNS configuration instructions** (A record for a root domain, CNAME for a subdomain)
  with the platform's target address.
- Make the **edge resolve the `Host` header against the registry** so a bound domain serves the
  owner's generated site output, while unbound hosts still return `404`.

## Capabilities

### New Capabilities

(none)

### Modified Capabilities

- `custom-domain`: the "configure a custom domain" and "DNS configuration instructions"
  requirements gain validation, ownership, uniqueness and target-address scenarios.

## Impact

- `edge-host/src/routes.h` (new `/api/domains` endpoints), `edge-host/src/models.h` +
  migration for a `custom_domains` table, `edge-host/src/main.cpp` (Host routing from the
  registry), `admin-panel/index.html` (domain section + DNS instructions).
- `tests/test_platform_api.py` (new domain-binding tests).
- Routing for existing generated domains must keep working unchanged.
