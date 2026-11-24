## Why

Um site com domínio próprio (ex.: `samarqand.org`) funcionava no apex, mas `https://www.samarqand.org` falhava com `ERR_SSL_PROTOCOL_ERROR`: o `tls-ask` do Caddy e o roteamento só reconheciam o hostname exato do vínculo, então nenhum certificado era emitido para o `www`.

## Changes

- Todo domínio próprio vinculado passa a servir também `www.<domínio>`, sem novo vínculo e sem custo de plano.
- O `www` herda o vínculo e a verificação TXT do domínio raiz (roteamento, `tls-ask`, checagem de host do growth).
- Novo endpoint `POST /api/domains/{domain}/www-check` que informa se o DNS de `www.<domínio>` aponta para a plataforma.
- Painel: bloco "Subdomínio www" com instruções de DNS e botão "Verificar www"; `GET /api/domains` expõe `www`.
- Vínculo explícito de `www.<domínio>` continua tendo prioridade sobre o alias.

## Capabilities

### New Capabilities

### Modified Capabilities
- `custom-domain`: adiciona o alias `www` automático e a verificação de DNS do `www`.

## Impact

- `edge-host/src/domain_verify.h`, `routes.h`, `main.cpp`, `growth.h`
- `admin-panel/index.html`
- `ops/DOMAINS.md`, `docs/traceability.md`
- `edge-host/tests/test_domain_verify.cpp`
- Operação: o dono precisa criar um CNAME/A para `www` no DNS.
