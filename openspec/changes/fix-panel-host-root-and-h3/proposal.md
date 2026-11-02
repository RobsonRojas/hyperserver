## Why

Abrir `https://admin.ideiasemacao.com.br/` no navegador mostra "Não é possível acessar esse site" (`ERR_INVALID_RESPONSE`). Reproduzido com `curl`: `/admin/` responde 200, mas `/` no host do painel responde `404` com `Content-Length: 0`, sem `Content-Type` e sem corpo. O painel só é servido na raiz do host quando `HOST_ROUTING_ENFORCE=true` (`edge-host/src/main.cpp`, mapeamento de `/` para `/admin/index.html`), e o servidor roda com o padrão `false`. Quem digita o endereço do painel cai numa página de erro do navegador, sem pista do que fazer.

## What Changes

- Nos hosts do painel (admin e usuário), `/` passa a servir a página do painel mesmo com `HOST_ROUTING_ENFORCE=false`. Hosts de sites não mudam.
- Respostas de erro do edge (404 e demais 4xx/5xx geradas por ele) passam a ter `Content-Type` e um corpo mínimo, em vez de corpo vazio.
- Diagnosticar se o `ERR_INVALID_RESPONSE` vem só do 404 vazio ou também de HTTP/3: o Caddy anuncia `alt-svc: h3` e o `docker-compose.yml` publica apenas `443/tcp`. Se for o HTTP/3, publicar `443/udp` ou desligar o h3 no Caddy.
- Sem **BREAKING**: o comportamento com `HOST_ROUTING_ENFORCE=true` não muda.

## Capabilities

### New Capabilities

Nenhuma.

### Modified Capabilities

- `host-surface-routing`: a raiz de um host de painel passa a servir o painel independentemente do modo de enforcement, e erros do edge passam a ter corpo e tipo de conteúdo.

## Impact

- `edge-host/src/main.cpp`: despacho da raiz e respostas de erro.
- `ops/Caddyfile.compose`, `docker-compose.yml` e `ops/TLS.md`: HTTP/3, conforme o diagnóstico.
- `tests/host_routing_smoke.sh`: casos para `/` nos hosts de painel com e sem enforcement.
- `ops/DEPLOY.md` e `ops/DOMAINS.md`: nota sobre a raiz dos hosts de painel.
