## 1. Configuração e classificação de host

- [x] 1.1 Ler `PLATFORM_BASE_DOMAIN`, `ADMIN_HOST`, `USER_HOST`, `RESERVED_LABELS`, `HOST_ROUTING_ENFORCE` do ambiente com defaults e validação
- [x] 1.2 Implementar `classify_host(host)` retornando `admin | user | site` (módulo testável em `edge-host/src/core`)
- [x] 1.3 Testes unitários de classificação (normalização, porta, caixa, host desconhecido)

## 2. Allowlist de rotas por superfície

- [x] 2.1 Definir tabela de rotas permitidas por superfície e aplicá-la no dispatch de `main.cpp` (404 fora da allowlist)
- [x] 2.2 Trocar `set_request_is_panel` para usar a superfície em vez do prefixo `/admin`
- [x] 2.3 Servir `admin-panel/` da raiz do host admin e o painel do usuário da raiz do host usuário; ajustar links absolutos e chamadas de API
- [x] 2.4 Manter comportamento por caminho quando `HOST_ROUTING_ENFORCE=false` e redirect temporário do host antigo
- [x] 2.5 Testes: `/admin/` em host de site → 404; site em host de painel → 404; `/api/admin/*` no host usuário → 404

## 3. Subdomínios da plataforma

- [x] 3.1 Validar rótulo (DNS label único, não reservado) e rejeitar reservados com 400
- [x] 3.2 Endpoint do painel para reivindicar/liberar `<sub>.<base>` criando `CustomDomain` verificado (origem `platform`), 409 se em uso, 403 se site de outro usuário
- [x] 3.3 Garantir que subdomínio atribuído é servido e não atribuído retorna 404
- [x] 3.4 Migração: detectar colisões com rótulos reservados e fazer backfill
- [x] 3.5 Testes de reivindicação, conflito, propriedade e liberação

## 4. Isolamento de sessão (tokens)

- [x] 4.1 Migration 024: coluna `surface` em `sessions`; gravar a superfície no login e no registro quando o roteamento por host está ativo
- [x] 4.2 `auth_user` rejeita o token emitido em outra superfície; tokens sem superfície continuam válidos até expirar
- [x] 4.3 Testes: token admin no host usuário (e o inverso) → 401; token na própria superfície → OK; token antigo → OK; token em host de site não autentica

## 5. TLS e operação

- [x] 5.1 Endpoint interno `/internal/tls-ask` que aprova apenas domínios verificados; não roteado pelo Caddy público
- [x] 5.2 Atualizar `ops/Caddyfile` e `ops/Caddyfile.compose`: hosts de painel, wildcard DNS-01, `on_demand_tls` com `ask`
- [x] 5.3 Imagem Caddy com o módulo DNS da GoDaddy e variáveis em `docker-compose.yml`
- [x] 5.4 Atualizar `ops/TLS.md`, `ops/DOMAINS.md`, `ops/DEPLOY.md` e `ops/SECRETS.md` (DNS, flags, rollout, rollback)
- [x] 5.5 Teste de ponta a ponta (`test_e2e.sh`) com os três hosts via cabeçalho `Host`
