## Why

Hoje o painel admin (`/admin`), a API e os sites de clientes são servidos pelo mesmo host, separados apenas por prefixo de caminho. Isso mistura superfícies de risco diferentes (cookies/sessões, CSP, rate limit) e impede uma URL limpa por público. A plataforma passa a ter domínio próprio (`ideiasemacao.com.br`) e precisa separar por host: administração, painel do usuário e sites hospedados.

## What Changes

- `admin.ideiasemacao.com.br` serve somente o painel administrativo e suas rotas de API de admin.
- `usuario.ideiasemacao.com.br` serve somente o painel do usuário (dashboard, editor, billing) e a API correspondente.
- Sites hospedados são servidos por (a) domínio próprio verificado do cliente ou (b) subdomínio gratuito da plataforma `<subdominio>.ideiasemacao.com.br` .
- O edge host passa a classificar cada requisição pelo `Host` em uma superfície (`admin`, `user`, `site`) e a aplicar rotas permitidas por superfície; rotas de uma superfície em outro host retornam `404`.
- Rótulos reservados (`admin`, `usuario`, `www`, `api`, etc.) não podem ser reivindicados como subdomínio de site.
- Tokens de sessão vinculados à superfície que os emitiu: um token de admin não vale no host de usuário e vice-versa, e nenhuma rota autenticada existe no host de sites.
- Caddy passa a emitir certificados para `admin.`, `usuario.` e wildcard `*.ideiasemacao.com.br` (DNS-01); domínios próprios continuam via on-demand TLS restrito a domínios verificados.
- **BREAKING**: `/admin/*` e as rotas do painel deixam de funcionar no host de sites; o acesso por caminho no host raiz é descontinuado (redirect temporário configurável).

## Capabilities

### New Capabilities
- `host-surface-routing`: classificação do host em superfície (admin, usuário, site), allowlist de rotas por superfície, rótulos reservados e domínio-base configurável.

### Modified Capabilities
- `edge-routing`: o roteamento por `Host` passa a resolver primeiro a superfície e, para sites, também o subdomínio da plataforma.
- `tls-termination`: certificados para os hosts de painel, wildcard da plataforma e on-demand restrito a domínios verificados.
- `custom-domain`: subdomínio gratuito `<sub>.<base>` é atribuído sem verificação DNS (domínio da plataforma) e é único globalmente; DNS de domínio próprio aponta para o edge.

## Impact

- `edge-host/src/main.cpp` (dispatch por host, hoje por caminho), `routes.h`, `api.h` (`set_request_is_panel`), sessões em `routes.h`/`models.h` (migration 024).
- `ops/Caddyfile`, `ops/Caddyfile.compose`, `docker-compose.yml` (variáveis `PLATFORM_BASE_DOMAIN`, `ADMIN_HOST`, `USER_HOST`), `ops/TLS.md`, `ops/DOMAINS.md`.
- DNS: registros A/AAAA para `admin`, `usuario` e wildcard `*`; wildcard via DNS-01 com o módulo GoDaddy do Caddy.
- Painéis estáticos em `admin-panel/` passam a ser separados por host; links absolutos e chamadas de API precisam de ajuste.
- Migração: subdomínios existentes que colidem com rótulos reservados.
