## 1. Edge

- [x] 1.1 Add `www_alias_apex` helper in `domain_verify.h` with unit test
- [x] 1.2 Use the apex binding in `tls_ask_allowed`, site routing (`main.cpp`) and `host_serves_own_site` (`growth.h`)
- [x] 1.3 Expose `www` in the domain JSON and add `POST /api/domains/{domain}/www-check`

## 2. Panel and docs

- [x] 2.1 Add the "Subdomínio www" block and "Verificar www" button in `admin-panel/index.html`
- [x] 2.2 Document in `ops/DOMAINS.md`
- [x] 2.3 Add traceability row in `docs/traceability.md`

## 3. Verification

- [x] 3.1 Build `edge_host` and run `test_domain_verify`
- [ ] 3.2 Add an API test in `tests/test_platform_api.py` for `www-check` and www routing
- [ ] 3.3 Deploy and confirm `https://www.samarqand.org` serves with a valid certificate
