# Design: productionize-runtime-p1

## Context

O deploy é nativo/systemd (`ops/`) e o `add-ops-foundation` excluiu Docker explicitamente; a análise agora pede container-first como P1.2. O edge serve com `sendfile(2)` sem compressão/`ETag`; o rate limiter em `api.h` mantém estado por worker; a geração roda `popen()` síncrono em `routes.h`; `/metrics` (entregue em `add-ops-foundation`) expõe apenas contadores básicos. Não há alvo de testes C++ (`ctest`) nem checagem de aderência spec↔código. Ver `proposal.md` para a motivação.

## Goals / Non-Goals

**Goals:**
- Ambiente reproduzível e versionado sem dependência da máquina do operador.
- Respostas menores e revalidação barata sem perder o `sendfile(2)`.
- Limite de taxa efetivo igual ao configurado, independente do worker.
- Geração fora do request path, observável e com backpressure.
- Latência e tráfego por domínio visíveis.
- Base de testes C++ e rastreabilidade spec↔código no CI.

**Non-Goals:**
- Escala multi-node (fica em `plan-scale-out`).
- Substituir o Caddy por TLS nativo.
- Mudar o protocolo HMAC de deploy.
- Métricas de negócio (leads/analytics pertencem a `add-growth-features`).
- Reescrever o servidor em framework externo.

## Decisions

### D1 — Imagem multi-stage Debian slim + compose com Caddy
Estágio `build` (`debian:bookworm-slim` + g++/cmake/sqlite3-dev/python3) compila em Release; estágio final `debian:bookworm-slim` copia binário, `ai-landing-engine/`, `ops/` e libs de runtime. Usuário `superserver` (UID fixo), `HEALTHCHECK` em `/healthz`, `STOPSIGNAL SIGTERM`, `ENTRYPOINT` via `tini` para reap de zumbis (o master já faz prefork). Compose: `edge` (rede interna), `caddy` (portas 80/443), volumes `data`, `sites`, `certs`, `logs`. Imagens por tag imutável `superserver:<git-sha>`; `latest` é só alias.
- *Alternativas:* (a) distroless/scratch — precisa de Python e sqlite; inviável sem trabalho extra; (b) Alpine/musl — build C++ e sqlite mais frágeis; (c) Nix — reprodutível, mas curva operacional alta para o time.
- O deploy nativo continua suportado durante a transição; os dois caminhos compartilham o mesmo binário e variáveis.

### D2 — Pré-compressão no render, negociação no edge
A engine grava `.gz` (zlib) e `.br` (brotli) para assets textuais acima de 1 KB (`html`, `css`, `js`, `svg`, `json`, `xml`). O edge escolhe a variante por `Accept-Encoding` com q-values, adiciona `Vary: Accept-Encoding`, calcula `ETag` forte por variante a partir de tamanho+mtime+inode do arquivo fonte, responde `304` a `If-None-Match` correspondente e aplica `Cache-Control`:
- HTML: `public, max-age=0, must-revalidate`
- assets com hash no nome: `public, max-age=31536000, immutable`
- demais: `public, max-age=3600`
- *Alternativas:* (a) compressão on-the-fly — CPU por request, pior para o modelo estático; (b) só no Caddy — perde o controle de `ETag`/métricas no edge e não cobre o bind interno; (c) negociar sem pré-gerar — mesmo custo de CPU.
- Se a variante não existir (sites antigos), serve o arquivo plano; o próximo re-render gera as variantes.

### D3 — Rate limit global em memória compartilhada
O master cria um segmento `mmap(MAP_SHARED|MAP_ANONYMOUS)` antes do `fork` com uma tabela hash de tamanho fixo (ex.: 16k buckets) de contadores atômicos por `(cliente, rota)` e um slot de janela. Workers usam CAS atômico; sem mutex. Expiração por varredura incremental (clock sweep) para não bloquear. O segmento sobrevive ao respawn de worker porque pertence ao master. `RATE_LIMIT_GLOBAL=true` default após testes; a flag mantém o comportamento antigo como rollback.
- *Alternativas:* (a) arquivo/lock — I/O e contenção; (b) Redis — dependência externa desnecessária no single-node; (c) limite no Caddy — não vê a granularidade por rota/operação.

### D4 — Fila de jobs com runner dedicado supervisionado
Tabela `generation_jobs` (`id`, `site_id`, `kind`, `state`, `attempts`, `idempotency_key`, `requested_version`, `release_id`, `error_code`, timestamps). Handlers HTTP apenas inserem o job (com chave de idempotência `site_id+content_version+kind`) e respondem `202` + `Location: /api/jobs/<id>`. Um processo `job-runner` (supervisionado pelo master, 1–2 instâncias) reivindica jobs com `BEGIN IMMEDIATE`/lease, executa a engine pelo helper shell-free (D7 da mudança de segurança), publica o release com `renameat2` e atualiza o estado. Coalescência: índice único parcial em `(site_id)` para `state in ('queued','running')`; novo pedido atualiza a versão do job existente. Retry com backoff exponencial (3 tentativas) e `JOB_QUEUE_MAX`; acima disso, `503` com `Retry-After`.
- *Alternativas:* (a) thread pool no worker — um crash derruba o worker e o job fica órfão; (b) fila externa (Redis/SQS) — dependência antecipada de `plan-scale-out`; (c) processar no próximo request (lazy) — latência imprevisível.
- O runner é separado para isolar CPU/memória da engine e permitir reinício sem afetar o serving.

### D5 — Métricas de latência e por domínio no segmento compartilhado
Reutilizar o segmento do master: histograma de latência com buckets fixos (1, 5, 10, 25, 50, 100, 250, 500, 1000, 2500 ms, +Inf) e tabela hash limitada de hosts (máx. 1024, overflow `_other`, hosts inválidos não entram). `/metrics` expõe JSON com percentis calculados a partir dos buckets (interpolação simples) e contadores por host/status; opcionalmente um endpoint texto no formato Prometheus sob flag.
- *Trade-off:* percentis por buckets são aproximados; suficiente para alerta. Cardinalidade limitada evita explosão de memória.

### D6 — Qualidade: módulos puros + doctest + gate de cobertura
Extrair para `edge-host/src/core/`: `http_parser`, `path_safety`, `hmac`, `router`, `rate_limit` (sem I/O). Testes com **doctest** (header único, sem rede, rápido) em `edge-host/tests/`, registrados no CMake com `ctest`. CI roda `ctest` e `gcovr` com gate inicial de 60% de linha nos módulos core, subindo por ratchet. Rastreabilidade: `docs/traceability.md` mapeia `capability/requirement → teste ou verificação manual`; um script no CI confere que capabilities tocadas por uma mudança têm entrada, e o Definition of Done inclui a revisão spec↔código.
- *Alternativas:* GoogleTest (mais pesado), Catch2 (também header-only, mas compilação mais lenta); rastreabilidade 100% automatizada (RTM real) é cara — checklist + script é suficiente para o tamanho do time.

### D7 — CI de container e smoke test
Workflow constrói a imagem, sobe `edge` com SQLite temporário, espera `/healthz` e executa um smoke test de site estático (container saudável, porta interna não exposta). Build com cache de camadas e SBOM leve (labels + `docker sbom` opcional).

## Risks / Trade-offs

- [Imagem maior que o binário nativo] → multi-stage + `--no-install-recommends`; meta < 250 MB; o ganho de reprodutibilidade compensa.
- [Pré-compressão aumenta o tempo de render e o uso de disco] → apenas textuais > 1 KB; medir no benchmark; `.gz`/`.br` são descartáveis e regenerados no render.
- [Rate limit em segmento fixo pode colidir/expulsar entradas] → tabela com clock sweep e tamanho configurável; teste de carga com muitos clientes para validar.
- [Fila em SQLite pode virar gargalo] → runner dedicado, transações curtas, índice parcial; migrar para fila externa apenas em `plan-scale-out`.
- [Métricas aproximadas por bucket] → aceitável para alerta; documentar a limitação; histograma com +Inf evita erro grosseiro.
- [Cobertura de 60% pode ser baixa para código crítico] → ratchet por módulo, com foco inicial em parser/path/HMAC; revisão manual obrigatória em PRs de segurança.
- [Dois caminhos de deploy (nativo e container) temporariamente] → mesma imagem/binário e mesmas variáveis; documentar que o container é o caminho recomendado e o nativo, legado suportado.

## Migration Plan

1. Extrair módulos + testes + CI (sem mudança de comportamento) — base para o resto.
2. Ativar compressão no render e negociação no edge com flag; re-render dos sites existentes em background.
3. Ativar rate limit global com flag; comparar contadores com o modo antigo.
4. Introduzir a fila e migrar a rota de geração para `202` + status, mantendo um modo síncrono temporário por flag (`ASYNC_GENERATION=false`) para rollback.
5. Publicar imagem e compose; validar em staging; migrar produção do systemd para compose.
- **Rollback:** flags `COMPRESSION_ENABLED`, `RATE_LIMIT_GLOBAL`, `ASYNC_GENERATION`; retorno da imagem anterior preservando volumes; nenhuma migração destrutiva.
