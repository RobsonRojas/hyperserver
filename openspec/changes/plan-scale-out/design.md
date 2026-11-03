# Design: plan-scale-out

## Context

Hoje o edge é single-node por construção: metadados em SQLite local (`sqlite_orm`), output dos sites em diretório local, `renameat2` para publicação, mutex in-process por site e 4 workers fixos. O objetivo desta mudança é **documentar o teto e preparar a saída** sem transformar o modo single-node em cidadão de segunda classe — ele continua sendo o default de desenvolvimento e de implantações pequenas. Ver `proposal.md` e T1.

## Goals / Non-Goals

**Goals:**
- Medir e publicar o teto de capacidade por nó, com sinais de saturação e degradação previsível.
- Permitir que metadados e output vivam fora do nó, com publicação versionada e atômica.
- Coordenar geração/deploy/rate limit entre nós e servir qualquer Host em qualquer nó.
- Migrar e reverter sem downtime e sem perda de dados.

**Non-Goals:**
- Kubernetes/operador próprio nesta fase (compose com múltiplos nós é suficiente para validar).
- Multi-região, anycast ou replicação geográfica.
- Sharding de tenants (o banco externo escala verticalmente primeiro).
- Migrar o modo single-node obrigatoriamente.
- CDN de terceiros (pode ser avaliado depois; o storage já habilita).

## Decisions

### D1 — Abstração de metadados com SQLite (default) e Postgres (cluster)
Interface `MetadataStore` para users, sessions, sites, domains, jobs, plans e audit; implementações `SqliteMetadataStore` (atual, via sqlite_orm) e `PostgresMetadataStore` (libpqxx). Migrações em SQL versionado com guards de dialeto; em cluster, a migração roda sob lock global e é registrada uma única vez.
- *Alternativas:* (a) SQLite replicado (Litestream) — ótimo para DR, mas continua single-writer; (b) CockroachDB — escala, porém custo/complexidade altos; (c) manter SQLite por nó com particionamento por tenant — exige roteamento e migração futura; o Postgres é o passo com melhor custo/benefício.
- O código existente não é reescrito: a implementação SQLite é preservada e a interface é extraída incrementalmente.

### D2 — Output em object storage S3-compatível com releases imutáveis
Cada render publica `sites/<site_id>/<release_id>/` (manifest com tamanhos/hashes). A tabela `active_release` guarda o ponteiro por site; a troca é uma transação no banco após upload completo e verificação do manifest. Nós mantêm cache local LRU com revalidação barata do ponteiro (TTL curto/`If-None-Match`), servindo por `sendfile(2)` no hit e preenchendo o cache a partir do storage no miss (com limite de concorrência e streaming para disco temporário).
- *Alternativas:* (a) NFS compartilhado — lock/consistência e desempenho ruins; (b) storage sem cache — latência e custo por request; (c) replicar arquivos entre nós — operação frágil.
- MinIO no compose para self-host; S3/R2 em produção, atrás de uma interface.

### D3 — Coordenação por leases no banco com fencing
Tabela `locks` (`resource`, `owner`, `fencing_token`, `expires_at`) implementa lease com fencing: quem assume um lease expirado recebe token maior, e a publicação só é aceita se o token ainda for o vigente. Locks por site (render/deploy) e por migração. Rate limit distribuído usa contadores atômicos no banco (token bucket por cliente/rota); Redis fica como otimização futura se a contenção justificar.
- *Alternativas:* (a) etcd/Consul — mais uma infraestrutura; (b) Redis locks (Redlock) — polêmico sob partição; (c) lock só local — não coordena nós.
- Fencing evita o cenário clássico de dois publishers após pausa/GC.

### D4 — Nós stateless e drenagem
Sessões já são hashes no banco; nenhum estado de sessão fica no processo. Qualquer nó resolve Host via metadados e serve o release ativo do storage/cache. Health check `/healthz` e drain: ao receber `SIGTERM`, o nó para de aceitar novas conexões, termina as em andamento e sai; o balanceador remove o nó da rotação.
- *Alternativas:* sticky sessions — desnecessário e frágil; cache por nó sem revalidação — serve release antigo.

### D5 — Capacidade medida com benchmark reproduzível
Cenários com `k6`/`wrk`: (a) estático pequeno (1 KB) e grande (100 KB), (b) API autenticada, (c) fila de render. Medir QPS, p50/p95/p99, CPU, RSS, I/O e número de sites por VPS de referência. Publicar tabela em `docs/capacity.md` com hardware, versão e data; limiares de alerta em 70/85/95%; saturação reaproveita o backpressure de `site-generation-jobs` e responde `503`/`429` em vez de colapsar.
- *Alternativas:* medir em produção — arriscado e não reprodutível; estimar sem medir — vira folclore.

### D6 — Migração online com dupla escrita e verificação
Backfill inicial + dupla escrita (SQLite e Postgres) por um período, com comparação por amostragem e contadores de divergência; cutover por flag `METADATA_BACKEND=postgres`. Output: publicar releases no storage e manter o diretório local como cache/fallback durante a transição. Rollback: voltar a flag para `sqlite` (dados novos precisam ser reconciliados pelo backfill reverso) — por isso a janela de dupla escrita só termina após verificação estável.
- *Alternativas:* janela de manutenção — simples, mas viola o requisito de migração sem downtime; replicação lógica — específica de Postgres e não cobre o SQLite de origem.

## Risks / Trade-offs

- [Divergência na dupla escrita] → verificação contínua, contadores de divergência, bloqueio de cutover se houver diferença, reconciliação antes de encerrar a janela.
- [Latência/custo do object storage] → cache local com revalidação e limite de concorrência; medir hit ratio.
- [Cache serve release antigo] → TTL curto + invalidação por evento; versão no caminho impede mistura.
- [Contenção de locks/rate limit no banco] → leases curtos, índices adequados e limite de operações; Redis como evolução.
- [Benchmark não representa produção] → documentar hardware/versão e manter margem de segurança; revalidar com tráfego real.
- [Complexidade prematura] → cluster é opt-in; single-node permanece default; a mudança entrega primeiro medição e documentação, depois o modo cluster.
- [Sessões e dados sensíveis no banco externo] → TLS, credenciais fora do repo, backup/restore testado e retenção já definida.

## Migration Plan

1. Publicar `docs/capacity.md` e alertas; medir o single-node atual (sem mudança de código).
2. Extrair `MetadataStore` mantendo SQLite como única implementação; testes de contrato.
3. Implementar output versionado em storage com cache local ainda no single-node (flag `STORAGE_BACKEND=local|s3`).
4. Implementar Postgres + dupla escrita; rodar verificação; cutover controlado.
5. Habilitar múltiplos nós atrás de balanceador; validar drenagem, locks e rate limit distribuído.
6. Documentar operação e rollback; manter o modo local como default de desenvolvimento.
- **Rollback:** flags `METADATA_BACKEND`, `STORAGE_BACKEND`; releases antigos permanecem no storage; banco SQLite preservado durante a janela de transição.
