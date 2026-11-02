## Context

Veja `proposal.md` (Why). O despacho por host está em `edge-host/src/main.cpp`: `host_routing::classify()` já devolve a superfície do host independentemente do enforcement, mas o mapeamento de `/` para `/admin/index.html` está dentro de `if (host_enforced)`. Por isso, com `HOST_ROUTING_ENFORCE=false` (padrão e estado atual do servidor), `/` cai no despacho de sites e devolve `404` vazio. O Caddy fica na frente, anuncia `alt-svc: h3` e o `docker-compose.yml` publica só `443/tcp`.

## Goals / Non-Goals

**Goals:**
- Abrir o host do painel pelo endereço raiz mostra o painel, sem depender do enforcement.
- Erros do edge nunca saem com corpo vazio.
- Descobrir, por evidência, se HTTP/3 contribui para o `ERR_INVALID_RESPONSE`.

**Non-Goals:**
- Ligar `HOST_ROUTING_ENFORCE`, que segue o rollout de `ops/DOMAINS.md`.
- Mudar o painel, as rotas permitidas por superfície ou a isolação de sessão.
- Redirecionar `/` para `/admin/`: o painel já usa rotas por hash (`#/login`), e servir na raiz mantém o mesmo endereço que o enforcement usa.

## Decisions

- **Mover o mapeamento de `/` para fora do `if (host_enforced)`**, limitado a `panel_surface`. Alternativa: redirecionar `/` para `/admin/`. Descartada porque o enforcement já serve o painel na raiz, e dois comportamentos diferentes para a mesma URL dificultariam o rollout. O risco é baixo: só afeta hosts que `classify()` já reconhece como admin ou usuário.
- **Corpo e `Content-Type` nos erros gerados pelo edge**, num ponto único de montagem de resposta de erro, com texto genérico igual para qualquer 404. Alternativa: tratar só o 404 da raiz. Descartada: o problema vale para qualquer erro com corpo vazio e o texto genérico preserva a regra de não revelar rotas de outras superfícies.
- **HTTP/3 só depois de medir.** Primeiro reproduzir no navegador (DevTools, aba Rede, coluna Protocolo) com e sem h3. Se h3 falhar, a correção preferida é publicar `443/udp` no compose e no firewall, porque mantém o h3. Desligar com `servers { protocols h1 h2 }` é o plano B, mais simples e sem perda funcional relevante.

## Risks / Trade-offs

- [Um site hospedado em host classificado como painel perderia a raiz] → `classify()` só marca como painel os hosts configurados em `ADMIN_HOST` e `USER_HOST`; coberto por cenário e teste de smoke.
- [Corpo de erro novo quebra algum cliente que esperava corpo vazio] → a API já responde JSON nos erros; o corpo novo vale só para respostas hoje vazias. Rodar `tests/` completos.
- [Não reproduzir `ERR_INVALID_RESPONSE` com `curl`] → o `curl` usado não tem HTTP/3 e não imita todos os cabeçalhos do Chrome; por isso o diagnóstico no navegador é uma tarefa explícita e a correção do 404 não depende dele.

## Migration Plan

1. Implementar, testar com `tests/host_routing_smoke.sh` e publicar uma release.
2. Fazer o deploy com `ops/setup-and-deploy.sh deploy` e conferir `curl -I https://admin.ideiasemacao.com.br/` (200).
3. Abrir no navegador. Se o erro persistir, aplicar a decisão de HTTP/3.
4. Rollback: `ops/rollback.sh` volta a release anterior; nenhuma migração de banco.
