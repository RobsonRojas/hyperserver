## 1. Safe fetch (edge)

- [x] 1.1 Add URL validation: http/https only, ports 80 and 443, host length and characters checked
- [x] 1.2 Add address classifier rejecting loopback, RFC1918, link-local, CGNAT, multicast and metadata ranges, with unit tests for each range
- [x] 1.3 Implement fetch: resolve once, connect to the checked address with the original Host header, manual redirects (max 3) re-checked each hop
- [x] 1.4 Enforce 2 MB body cap, 10 s total time limit, no cookies or Authorization header, identifying User-Agent
- [x] 1.5 Add per-user rate limit with key prefix `site-import:` using the existing token-bucket table

## 2. Analysis and mapping (engine)

- [x] 2.1 Create `ai-landing-engine/site_import.py` with a `preview` CLI reading the fetched HTML on stdin and printing the mapping report as JSON
- [x] 2.2 Extract title, first h1, meta description, header or nav links, theme colours and repeated card-like items
- [x] 2.3 Score each template's fields against the extraction and choose the closest; return the chosen template and the unmapped element list
- [x] 2.4 Return a clear "nothing usable" report for empty or script-only pages
- [x] 2.5 Add engine tests with fixture pages (landing, catalogue, empty, script-only)

## 3. Endpoints and storage (edge)

- [x] 3.1 Add migration for the import preview table (owner, mapped data JSON, template, expiry) and the audit kind for imports
- [x] 3.2 Implement `POST /api/sites/import/preview`: validate, fetch, call the engine, store the preview with a 30-minute expiry, return the report and preview token
- [x] 3.3 Implement `POST /api/sites/import`: require the preview token of the same user, require the ownership statement, create the site through the existing create path with the mapped data, write the audit row, delete the preview
- [x] 3.4 Reject expired, foreign or reused preview tokens with the right status codes
- [x] 3.5 Expire old preview rows at startup or on each preview request

## 4. Panel UI

- [x] 4.1 Add the "Migrar site" option next to template selection in the Create Site flow
- [x] 4.2 Build the URL form, the preview screen (template, mapped fields, unmapped list), the template change control and the ownership checkbox
- [x] 4.3 Show errors from the endpoints in plain language (blocked address, too large, timed out, rate limited)

## 5. Tests

- [x] 5.1 Edge tests for the address classifier and redirect re-check, using a local stub resolver
- [x] 5.2 End-to-end test: preview then create from a stub site served locally; check the created site is editable through the content editor
- [x] 5.3 End-to-end test: private address, non-http scheme, oversized page, rate limit, missing ownership statement, expired token
- [x] 5.4 Test that the created site makes no request to the source URL when visited

## 6. Documentation and compliance

- [x] 6.1 Update the privacy record and subprocessor notes for the outbound fetch and the stored preview
- [x] 6.2 Document the import in the user guide and the ownership statement wording (for legal review)
- [x] 6.3 Add the new endpoints to the traceability map

## Progresso da implementação

- 1.1 a 1.5: `edge-host/src/import_fetch.h` (URL, classificador de endereços, redirecionamentos revalidados, limite de 2 MB e 10 s, sem cookies). Limite por usuário com o limitador existente, chave `site-import:`.
- 2.1 a 2.5: `ai-landing-engine/site_import.py` (`extract`, `map`, `create`), testes de fixtures em `ai-landing-engine/tests/test_site_import.py`.
- 3.1 a 3.5: migração 019 (`import_previews`, guarda só os fatos extraídos), `POST /api/sites/import/preview`, `POST /api/sites/import/map`, `POST /api/sites/import`. Prévia de uso único, 30 minutos, dono verificado; expiradas são limpas a cada prévia.
- 4.1 a 4.3: opção "Migrar site" em Criar site, com prévia, troca de template, declaração de titularidade e erros em linguagem simples.
- 5.1 a 5.4: `tests/test_import_fetch.cpp` (classificador, URL, chunked), `tests/test_site_import.py` (19 testes: prévia, redirecionamento, endereço privado, esquemas inválidos, tamanho, tempo, status, criação editável, sem requisição à origem, declaração, uso único, dono, expiração, mapeamento para outro template, auditoria, limite de uso).
- 6.1 a 6.3: entrada no ROPA (`site_import`), frase na política de privacidade, `ops/privacy/IMPORT.md` (texto da declaração pendente de revisão jurídica), linhas em `docs/traceability.md`.

Limites conhecidos:
- O caminho HTTPS usa verificação de certificado do sistema, mas não há teste de ponta a ponta com HTTPS (o stub é HTTP). A verificação está coberta por leitura de código.
- Porta diferente de 80/443 só é aceita com `EDGE_DEV_MODE=1` e `IMPORT_ALLOW_LOOPBACK=1`, usados pelo stub de teste.
- A busca no edge é síncrona: uma página lenta ocupa um worker por até 10 s.
- Uma execução da suíte (de 115 s) teve a conexão fechada sem resposta em um teste de criação, sem log de erro identificado; não reproduzida em seis execuções seguintes.
- Suíte completa afetada: 136 testes, todos passando.

