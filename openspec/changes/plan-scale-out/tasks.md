# Tasks: plan-scale-out

> **Nota (change `migrate-sqlite-to-postgres`):** cobertas por aquela change, com testes: 2.1 (camada de acesso `store.h`/`repo.h`), 2.2, 2.3
> (backend Postgres e migrações), 2.4 e 4.2 (lock global de migração: `ops/pg_migrate.py migrate`), 2.6 (`reverse`). **Substituída por decisão:** 2.5
> (dupla escrita; ver o design D7 de lá). **Continuam abertas, porque exigem ambiente que não existe aqui:** 5.2 (migração em staging real),
> 5.3 (vários nós atrás de um balanceador real; só houve dois nós no mesmo Postgres no ensaio de deploy), 1.2 e 3.5. Os checkboxes abaixo não foram alterados.

## 1. Capacidade e saturação

- [x] 1.1 Criar cenários de benchmark (`k6`/`wrk`) para estático pequeno/grande, API autenticada e fila de render — `tests/bench/capacity_bench.py` (Python asyncio, sem dependência: `k6` e `wrk` não estão instalados aqui); cenários: estático pequeno e de 100 KB, API autenticada, fila de geração, sites por disco
- [ ] 1.2 Executar em hardware de referência e publicar `docs/capacity.md` com QPS, latências, CPU/RSS/IO, sites por VPS, versão e data — feito no notebook de desenvolvimento (`docs/capacity.md`, com hardware, versão e data); falta rodar na VPS de referência de produção
- [x] 1.3 Definir limiares de alerta em 70/85/95% e integrar às métricas existentes — métricas `superserver_saturation_ratio{resource=...}` e `ops/alerts/capacity.rules.yml` (70, 85 e 95%)
- [x] 1.4 Reaproveitar o backpressure de geração para degradação graciosa (`503`/`429`) e validar recuperação automática — `tests/test_scale_out.py::DegradationTests`: 503 com `Retry-After`, sites publicados seguem servindo, recuperação sem reinício
- [ ] 1.5 Reexecutar o benchmark em releases que alterem serving/render e atualizar o relatório

## 2. Abstração de metadados

- [ ] 2.1 Extrair a interface `MetadataStore` para users, sessions, sites, domains, jobs, plans e audit, mantendo a implementação SQLite atual — NÃO feito: exige trocar o acesso a dados de todo o edge e um Postgres para testar (veja `docs/cluster.md`). Plano por etapas, com o tamanho medido (210 `sqlite3_prepare`, 96 `jobs::Db`, 22 `BEGIN IMMEDIATE`) e a recomendação de medir a capacidade antes, em `docs/postgres-migration-plan.md`
- [ ] 2.2 Criar testes de contrato executados contra SQLite e, quando configurado, Postgres — feito só para a ferramenta de migração: `tests/test_pg_migrate.py` (5 testes, contra um Postgres 17 descartável; pula sem `PG_TEST_PSQL`). Faltam os testes de contrato da camada de acesso do edge, que depende de 2.1
- [ ] 2.3 Implementar `PostgresMetadataStore` e migrações com guards de dialeto
- [ ] 2.4 Executar migração sob lock global e registrar aplicação uma única vez no cluster — feito para `ops/pg_migrate.py backfill` (advisory lock + tabela marcadora, segunda execução não faz nada; testado). Falta o `apply_migrations` do próprio edge
- [ ] 2.5 Implementar dupla escrita e verificação por amostragem com contadores de divergência
- [ ] 2.6 Implementar backfill reverso e rollback para SQLite documentados e testados — `ops/pg_migrate.py reverse` reconstrói um SQLite novo (nunca sobrescreve) com o DDL original, testado ida e volta sem perda. Falta o rollback por flag, que depende de 2.3/2.5

## 3. Output versionado e cache

- [x] 3.1 Definir interface de storage (`local|s3`) e implementar publicação imutável `sites/<id>/<release>/` com manifest de hashes — `ai-landing-engine/release_store.py` (`local` e `s3` com SigV4), manifesto com hashes, verificação antes de ativar
- [x] 3.2 Implementar tabela `active_release`, troca transacional do ponteiro e rejeição de publicação sem manifest válido — desvio: o ponteiro é o objeto `sites/<domínio>/ACTIVE.json` no próprio storage (uma escrita atômica), não uma tabela; recusa token mais antigo
- [ ] 3.3 Implementar cache local LRU com revalidação de ponteiro, `sendfile` no hit e preenchimento limitado no miss — NÃO feito como descrito (LRU com `sendfile` a partir do storage no edge). Em seu lugar, `release_store.py sync` materializa o release inteiro no diretório local do nó, com hashes conferidos e troca atômica
- [x] 3.4 Garantir que falha de upload não troque a versão ativa e que rollback por ponteiro funcione
- [ ] 3.5 Implementar MinIO no compose e configuração S3/R2 por ambiente — configuração S3/R2 por ambiente feita; o MinIO no compose não foi subido nesta máquina
- [x] 3.6 Testes: outro nó serve o release sem copiar do publicador, troca atômica, cache hit/miss e rollback

## 4. Coordenação distribuída e nós stateless

- [x] 4.1 Implementar tabela `locks` com lease, fencing token e recuperação de lock expirado — `edge-host/src/locks.h` e `edge-host/tests/test_locks.cpp`
- [ ] 4.2 Aplicar lock de site em render/deploy e lock global em migração, rejeitando publicação com token vencido — feito para a geração (runner): lease `site:<domínio>` e fencing conferido pelo motor antes da troca. Deploy (`deploy.h`) também feito: lease `site:<domínio>` (409 se outro nó publica), fencing conferido antes da troca, lease liberado por RAII em toda saída; testes do edge passam (11/11), sem teste de integração concorrente do `/deploy` ainda. Falta o lock global de migração
- [x] 4.3 Implementar rate limit distribuído por contador atômico no banco
- [x] 4.4 Implementar drenagem em `SIGTERM` e health check para remoção do balanceador
- [x] 4.5 Testes: dois publishers concorrentes serializados, lock obsoleto recuperado, limite compartilhado entre nós e drenagem sem cortar requisições

## 5. Migração e operação

- [x] 5.1 Implementar flags `METADATA_BACKEND` e `STORAGE_BACKEND` com default local — `METADATA_BACKEND` aceita só `sqlite` (outro valor impede o início); `STORAGE_BACKEND` e `RATE_LIMIT_BACKEND` com padrão local
- [ ] 5.2 Executar migração de um ambiente real de staging sem downtime, com verificação e rollback
- [ ] 5.3 Validar múltiplos nós atrás de balanceador com qualquer nó servindo qualquer Host
- [ ] 5.4 Documentar operação do cluster, backup/restore do banco externo e do storage, e custos esperados — `docs/cluster.md` e `docs/capacity.md`; sem banco externo ainda, não há backup/restore dele a documentar
- [ ] 5.5 Rodar suíte completa e registrar os resultados da migração no `docs/capacity.md`
