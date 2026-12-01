# Plano: metadados em Postgres (tarefas 2.1 a 2.6 de `plan-scale-out`)

> **Estado atual (change `migrate-sqlite-to-postgres`):** este documento era o plano. **Foi executado**, com uma decisão
> diferente: em vez de dupla escrita (etapa F), a virada usa congelamento curto de escrita, verificação obrigatória e
> caminho de volta. O que existe hoje: `store.h` (dois backends), `repo.h` (no lugar do sqlite_orm), `ops/pg_migrate.py`
> (`backfill`, `verify`, `reverse`, `migrate`, `crm-import`), CRM no banco central, backup do Postgres, deploy com passo de
> banco e ensaio de deploy do zero. Operação: `docs/cluster.md`; roteiro da virada: `docs/postgres-cutover.md`; resultados:
> `docs/postgres-migration-report.md`. O texto abaixo é o plano original, mantido como registro das decisões e das medidas.

Documento de planejamento original (ver o aviso acima: hoje `METADATA_BACKEND=postgres` é aceito; valor desconhecido ou Postgres que não responde impede a partida).

**Já existia quando este plano foi escrito (fora do edge):** `ops/pg_migrate.py` copia esquema e dados do SQLite para o Postgres (`backfill`, uma vez, sob lock global), compara tabela a tabela (`verify`, com `--prom-file` para `superserver_metadata_divergence_total`) e reconstrói um SQLite a partir do Postgres (`reverse`). O esquema vem do SQLite vivo, sem depender dos arquivos de migração. Testes: `tests/test_pg_migrate.py`. Na época faltava o edge falar com o Postgres (etapas A, B e D abaixo): isso foi feito.

## 1. O tamanho real do problema

Medido em `edge-host/` (13 806 linhas de C++ em `src/`):

| O que | Quantidade | Consequência |
|---|---|---|
| Chamadas `sqlite3_prepare*` (SQL escrito à mão) | 210, em 11 arquivos (116 só em `routes.h`) | São a maior parte do trabalho |
| Usos de `jobs::Db` (conexão crua do SQLite) | 96 | Cada um abre o arquivo e fala SQLite direto |
| sqlite_orm (`get_all`, `insert`, `update`, `remove`) | cerca de 70 pontos, todos em `main.cpp` e `routes.h` | Só `main.cpp` define o esquema do ORM (`make_storage`) |
| Tabelas | 55, em 32 migrações | |
| `BEGIN IMMEDIATE` | 22 | Semântica de trava de escrita do SQLite; no Postgres vira transação com `SELECT ... FOR UPDATE` ou advisory lock |
| `INSERT OR ...` | 20 | Vira `INSERT ... ON CONFLICT` |
| `AUTOINCREMENT` | 37 nas migrações | Vira `GENERATED ... AS IDENTITY` |
| `datetime(`, `strftime`, `julianday` | 16 | Funções de data com outra sintaxe |
| `last_insert_rowid` | 5 | Vira `RETURNING id` |
| `PRAGMA` | 7 | Não existe no Postgres |

A conclusão importante: **a troca não é uma interface em cima do sqlite_orm**, como o design D1 supunha. O ORM é a menor parte. O grosso é SQL cru espalhado em todos os módulos.

Também há dados que **não entram** nesta migração e continuam em arquivos locais: o SQLite por site do CRM (`crm_data/`) e o armazenamento dos sites (`output/`, que já tem a trilha de releases e S3). Com `RELEASES_ENABLED`, até os sites enviados por upload e as edições do agente publicam release, então o `output/` de cada nó é só um cache do ponteiro `ACTIVE.json` no armazenamento compartilhado; o `sync` reconstrói esse cache (e remove o que foi apagado) sem passar pelo Postgres.

Já existe no servidor de build o cabeçalho do `libpq` (`/usr/include/postgresql`), então a biblioteca cliente é viável sem dependência nova de terceiros além da `libpq-dev`.

## 2. Decisão recomendada antes de escrever código

A pergunta é se o Postgres é mesmo necessário agora. O que a migração compra é **mais de um nó escrevendo no mesmo banco**. O resto do cluster (drenagem, limite compartilhado, locks, releases) já existe e funciona com SQLite em disco compartilhado confiável. Opções, da mais barata à mais cara:

1. **Ficar em um nó por mais tempo.** O benchmark local indica folga grande; o limite da VPS de produção ainda não foi medido (tarefa 1.2). Medir primeiro.
2. **Litestream para réplica e recuperação** (design D1, alternativa a). Resolve a perda de dados e a recuperação em minutos, sem mudar o código. Continua com um escritor só.
3. **Migrar para Postgres** (este plano). Só se a medição de 1.2 mostrar que um nó não basta, ou se for exigida disponibilidade com mais de um nó.

Recomendo fazer **1 e 2 antes**, e abrir a migração como change própria quando houver o número que a justifique.

## 3. Plano em etapas (se for seguir)

Cada etapa termina com a suíte inteira verde e pode ser publicada sozinha.

**Etapa A. Uma camada de acesso fina (tarefa 2.1)**
- Criar `edge-host/src/store.h` com uma classe `Db` que encapsula conexão, `prepare/bind/step`, transação e `last_insert_id`. Tudo continua SQLite por dentro.
- Trocar os 210 `sqlite3_prepare` e os 96 `jobs::Db` por essa classe, módulo por módulo, do menor ao maior: `locks.h`, `abuse.h`, `analytics.h`, `billing.h`, `reports.h`, `jobs.h`, `stripe.h`, `growth.h`, `crm.h`, `routes.h` por último.
- Regra: nenhuma mudança de comportamento. Os testes existentes (354 de plataforma, 11 de C++) são a rede de segurança.
- Estimativa: a etapa mais longa, de várias semanas. Dá para parar aqui sem prejuízo: o código fica mais testável mesmo sem Postgres.

**Etapa B. Dialeto (tarefa 2.3, primeira parte)**
- Concentrar os trechos específicos (`datetime`, `strftime`, `INSERT OR`, `BEGIN IMMEDIATE`, `last_insert_rowid`) em funções da classe `Db` (`now_expr()`, `upsert()`, `begin_write()`, `insert_returning_id()`).
- Migrações: gerar duas versões a partir de uma fonte única (`AUTOINCREMENT` e `IDENTITY`), com um teste que compara os esquemas das duas.

**Etapa C. Testes de contrato (tarefa 2.2)**
- Um conjunto de testes que fala com a classe `Db` e roda contra SQLite e, quando `PG_TEST_DSN` existe, contra Postgres. Precisa de um Postgres de teste: `docker run postgres:16` (exige baixar a imagem, com sua autorização).

**Etapa D. `PostgresStore` (tarefa 2.3, segunda parte)**
- Implementação da `Db` sobre `libpq`, com pool de conexões por processo (o edge usa fork: cada worker abre o seu depois do fork, nunca antes).
- O ORM sqlite_orm sai do caminho: as 43 chamadas de leitura e 26 de escrita são reescritas sobre a `Db`, ou ficam só em SQLite por trás de um adaptador (decidir na etapa A).

**Etapa E. Migração sob lock global (tarefa 2.4)**
- `pg_advisory_lock` durante `apply_migrations`, e registro em `schema_migrations` dentro da mesma transação, para aplicar uma única vez no cluster.

**Etapa F. Dupla escrita e verificação (tarefa 2.5)**
- `METADATA_BACKEND=dual`: escreve nos dois, lê do SQLite. Um job amostra N linhas por tabela, compara e expõe `superserver_metadata_divergence_total{table}`. O cutover é bloqueado se o contador for maior que zero.
- Risco: a escrita nos dois não é atômica. Falha no Postgres não pode falhar a requisição; vai para uma fila de reconciliação.

**Etapa G. Rollback e backfill reverso (tarefa 2.6)**
- Script `ops/pg_to_sqlite.sh` (ou comando do edge) que reconstrói o SQLite a partir do Postgres. Teste: popular, migrar, voltar, comparar.

**Etapa H. Staging (tarefas 5.2 e 5.3)**
- Ensaiar tudo com uma cópia do banco de produção e dois nós atrás de um balanceador. É a única validação que conta.

## 4. O que preciso de você para avançar
- Decisão: seguir pelas opções 1 e 2 do item 2, ou abrir a migração agora.
- Se for a migração: autorização para baixar a imagem do Postgres para os testes, e um ambiente de staging.
- A medição de capacidade na VPS de produção (tarefa 1.2): `tests/bench/capacity_bench.py` roda lá sem mudanças.
