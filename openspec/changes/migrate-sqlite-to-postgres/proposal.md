## Why

Os metadados da plataforma (usuários, sessões, sites, domínios, cobrança, auditoria, filas) e os dados de CRM de cada site vivem em arquivos SQLite locais. Isso limita a plataforma a um nó, torna backup e recuperação dependentes do disco e impede que mais de um processo em máquinas diferentes escreva no mesmo estado. A change `plan-scale-out` deixou a abstração pronta (`store.h` com backend Postgres, `repo.h` no lugar do sqlite_orm, `ops/pg_migrate.py`); esta change **conclui a migração**: Postgres passa a ser o banco de produção de tudo, com prova de que os dados chegaram íntegros e de que o sistema se comporta igual.

## What Changes

- **Postgres como banco de produção** da plataforma: o `compose` sobe o serviço `postgres`, o esquema é criado uma única vez por `schema-init` e o edge roda com `METADATA_BACKEND=postgres`. SQLite continua suportado apenas como modo de desenvolvimento e de testes de unidade.
- **Dados do CRM por site também vão para o Postgres** ("tudo"): hoje cada site tem um arquivo `crm_data/<hash>.sqlite`; passam a ser tabelas no banco central, isoladas por `site_domain`, mantendo a cifragem por registro (AES-256-GCM com chave por site). A exclusão de um site continua apagando todos os registros e a chave.
- **Migração de dados sem perda**: `backfill` (cópia transacional sob lock global), `verify` (comparação tabela a tabela com contadores de divergência) e `reverse` (rollback para um SQLite novo). Procedimento de virada com congelamento curto de escrita, verificação obrigatória antes de liberar e caminho de volta documentado e ensaiado.
- **Compatibilidade de SQL e de transação**: tudo o que difere entre os motores fica em `store.h` (tempo, intervalos, upsert, LIKE, blob vazio, transação de escrita serializada, savepoint por comando). O restante do código não conhece o motor.
- **Testes extensivos** (requisito central desta change): a suíte completa roda nos dois motores; testes de fidelidade de dados com tipos difíceis; testes de concorrência (locks, rate limit, fila de jobs, dois nós); injeção de falha (Postgres cai, conexão cai no meio de transação, deploy interrompido); e um ensaio de ponta a ponta "deploy do zero" em contêineres.
- **Backup e restauração do Postgres** substituem o backup do arquivo SQLite em produção (`pg_dump` verificado por restauração em banco temporário).
- **BREAKING (operacional)**: em produção o edge deixa de ler `hosting_admin.sqlite` e `crm_data/`; a virada exige o procedimento de migração. Nenhum contrato de API muda.

## Capabilities

### New Capabilities

- `postgres-metadata-backend`: o edge executa sobre Postgres com o mesmo comportamento observável que sobre SQLite (seleção de backend, equivalência de SQL, transações, falha de conexão, esquema criado uma vez).
- `postgres-migration`: procedimento e ferramentas para levar os dados de SQLite para Postgres e voltar, com verificação de integridade, lock global e idempotência.
- `migration-verification`: o conjunto de testes que prova que migração e sistema estão corretos (paridade de suíte entre motores, fidelidade de dados, concorrência, falhas, ensaio de deploy do zero).

### Modified Capabilities

- `app-data-storage`: o armazenamento principal passa a ser o Postgres em produção; SQLite permanece como modo de desenvolvimento; migrações versionadas valem para os dois.
- `data-backup`: backup, retenção e verificação passam a ser do Postgres (dump consistente e restauração testada), mantendo as garantias já especificadas.
- `deploy-tooling`: o deploy inclui o banco, a criação idempotente do esquema e a checagem de saúde do Postgres antes de trocar a versão.

## Impact

- **Código**: `edge-host/src/store.h`, `repo.h`, `migrations.h`, `main.cpp` e todos os módulos que escrevem SQL; `crm.h`/`crm_routes.h` (mudança de armazenamento do CRM); `ops/pg_migrate.py`, `ops/pg_init.sh`, scripts de backup e de deploy.
- **Infra**: serviço Postgres 17 com volume próprio e rotina de backup; `libpq` na imagem; credenciais fora do repositório; rede interna apenas.
- **Testes**: `tests/run_suite_postgres.sh`, `tests/pgshim`, novos testes de fidelidade, concorrência e falha; CI passa a rodar a suíte nos dois motores.
- **Operação**: janela curta de congelamento de escrita na virada; runbook de migração, verificação e rollback; monitoramento de `superserver_metadata_divergence_total` e de conexões.
- **Risco principal**: diferenças de semântica entre motores (tipagem estrita, `GROUP BY`, concorrência). Mitigação: a suíte completa nos dois motores como portão de release, e verificação de dados obrigatória antes da virada.
