## Context

O edge host (C++, `edge-host/src/main.cpp`) despacha por caminho: `/admin*`, `/api/*`, `/site/<domain>/*` e, por fim, resolve o `Host` para um site (domínio próprio verificado). Há uma flag por requisição `set_request_is_panel` baseada em `/admin`. O Caddy termina TLS e repassa o `Host` original. Ver proposal.md (Why).

Restrições: o edge fala HTTP puro atrás do Caddy; domínios próprios exigem TXT verificado antes de servir (spec `custom-domain`); a tabela `CustomDomain` já mapeia domínio → site.

## Goals / Non-Goals

**Goals:**
- Um único ponto de decisão (`classify_host`) que define a superfície e filtra rotas.
- Subdomínios da plataforma servidos sem passo de verificação e sem emissão de certificado por site.
- Isolamento de sessão entre os painéis (admin e usuário) e os sites.

**Non-Goals:**
- Dois processos/binários separados por superfície.
- Multi-região ou CDN.
- Migrar os painéis estáticos para outro framework.

## Decisions

1. **Classificação no edge, não só no Caddy.** O edge decide a superfície pelo `Host` normalizado (já feito em `host_hdr`). Caddy só roteia TLS. *Alternativa:* Caddy com um upstream por host — rejeitada porque a defesa ficaria só na borda e testes do edge não cobririam a regra.
2. **Config por ambiente:** `PLATFORM_BASE_DOMAIN`, `ADMIN_HOST`, `USER_HOST` (defaults `ideiasemacao.com.br`, `admin.`/`usuario.` + base). Hosts vazios/dev (`localhost`) mantêm o comportamento por caminho atual quando `HOST_ROUTING_ENFORCE=false`, para não quebrar testes e dev local.
3. **Subdomínio da plataforma na tabela existente:** reutilizar `CustomDomain` com `domain = <sub>.<base>` e `verification_status = verified` criado no ato da reivindicação (origem `platform`). Unicidade global já é garantida pelo índice; evita nova tabela e reaproveita `domain_verify::servable`. *Alternativa:* resolver subdomínio sem registro (label = nome do site) — rejeitada: colide com nomes e não permite renomear.
4. **Rótulos reservados** em lista fixa no código + `RESERVED_LABELS` do ambiente, validados na reivindicação e em migração.
5. **Allowlist por superfície** como tabela de prefixos (`admin`: `/`, `/api/admin/`, assets do painel; `user`: `/`, `/api/` exceto admin, `/site-preview/`; `site`: conteúdo, `/api/leads`, `/privacy`, `/abuse/report`). Fora da tabela → `404`. `/healthz` e `/metrics` continuam bloqueados pelo Caddy.
6. **Token vinculado à superfície:** a autenticação é por token Bearer (guardado no cliente, isolado por origem), não por cookie. A tabela `sessions` ganha a coluna `surface` (migration 024), gravada no login/registro a partir do `Host`; `auth_user` rejeita o token quando a superfície da requisição difere da gravada. Tokens antigos (`surface` vazia) continuam válidos até expirar. Sem `HOST_ROUTING_ENFORCE` nada é gravado nem verificado. *Alternativa:* migrar para cookies `HttpOnly` — rejeitada aqui por exigir CSRF e reescrever o frontend; fica para outra change.
7. **TLS:** Caddy com wildcard `*.{$PLATFORM_BASE_DOMAIN}` via DNS-01 (imagem Caddy com o módulo `caddy-dns/godaddy`, provedor DNS da plataforma) e `on_demand_tls` com endpoint `ask` interno do edge (`/internal/tls-ask?domain=`) que responde `200` apenas para domínios verificados. *Alternativa:* HTTP-01 por subdomínio — rejeitada por rate limit do Let's Encrypt.

## Risks / Trade-offs

- [Wildcard exige credencial do provedor DNS no Caddy] → segredo fora do repositório (`ops/SECRETS.md`), escopo mínimo de token.
- [Endpoint `ask` exposto] → ouvir só na rede interna e não rotear pelo Caddy público.
- [Usuários existentes acessando `/admin` no host antigo] → redirect `302` temporário configurável até `HOST_ROUTING_ENFORCE=true`.
- [Subdomínios existentes que colidem com rótulos reservados] → migração detecta e lista; operador renomeia antes de ativar.
- [Token antigo (sem `surface`)] → aceito até expirar (TTL da sessão), sem invalidar ninguém na ativação.

## Migration Plan

1. Publicar DNS: `A admin`, `A usuario`, `A *` para o IP do edge.
2. Deploy com `HOST_ROUTING_ENFORCE=false`; validar painéis nos novos hosts.
3. Rodar migração de rótulos reservados e backfill de subdomínios da plataforma.
4. Ativar `HOST_ROUTING_ENFORCE=true`; painéis no host antigo passam a redirecionar/404.
5. Rollback: `HOST_ROUTING_ENFORCE=false` restaura o despacho por caminho.

## Open Questions

- A API de DNS da GoDaddy pode exigir conta elegível (limite mínimo de domínios); se a conta não for elegível, o wildcard DNS-01 falha e a alternativa é delegar a zona (ou só `_acme-challenge`) a outro DNS. Isso não muda specs nem tarefas.
