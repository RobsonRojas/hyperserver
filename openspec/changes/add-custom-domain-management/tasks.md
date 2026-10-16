## 1. Data Model and Migration

- [ ] 1.1 Add migration `010_create_custom_domains.sql` (id, user_id, site_id, domain unique, created_at)
- [ ] 1.2 Add a `CustomDomain` struct to `models.h` and register the table in `init_db()`

## 2. Domain API

- [ ] 2.1 Add `handle_domains_list` (GET) returning the caller's bindings
- [ ] 2.2 Add `handle_domain_create` (POST) validating the domain, checking ownership of the site and uniqueness
- [ ] 2.3 Add `handle_domain_delete` (DELETE) removing a binding the caller owns
- [ ] 2.4 Wire `/api/domains` routes in the router; return `400`/`403`/`409` per the spec

## 3. Edge Host Routing

- [ ] 3.1 Look up the `Host` in `custom_domains` and serve the bound site's output
- [ ] 3.2 Keep `output/<host>` fallback and `404` for unknown hosts
- [ ] 3.3 Remove or replace the unused hard-coded `domain_routing_table`/`handle_sni` stub

## 4. Panel UI

- [ ] 4.1 Add a domains section to the site view: list, add and remove bindings
- [ ] 4.2 Show DNS instructions with the configured target address (A record for root, CNAME for subdomain)

## 5. Tests

- [ ] 5.1 Test binding a domain to an owned site succeeds and appears in the list
- [ ] 5.2 Test binding another user's site returns `403`
- [ ] 5.3 Test binding an already-bound domain returns `409`
- [ ] 5.4 Test a malformed domain returns `400`
- [ ] 5.5 Test a bound domain resolves by `Host` to the owner's site output
- [ ] 5.6 Run `tests/test_platform_api.py` and `openspec validate --strict`
