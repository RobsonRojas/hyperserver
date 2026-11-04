## Context

A change `plan-scale-out` entregou a base técnica (ver `proposal.md`, Why): `store.h` concentra o acesso a banco com dois backends (SQLite e Postgres via libpq), `repo.h` substituiu o sqlite_orm, `ops/pg_migrate.py` copia/verifica/reverte, `--init-schema` cria o esquema e `tests/run_suite_postgres.sh` roda a suíte contra Postgres. Estado medido antes desta change: a suíte inteira (366 testes) passa em SQLite; no Postgres a primeira rodada teve 11 falhas e 62 erros, quase todos testes que abriam `hosting_admin.sqlite` direto, e o log do próprio Postgres expôs os bugs reais de SQL (referências ambíguas em `ON CONFLICT`, `GROUP BY` solto, blob `x''`, subconsulta sem alias), já corrigidos. Falta fechar a paridade, mover o CRM por site, endurecer falhas de conexão e provar tudo.

Restrições: o edge usa `fork()` (um processo mestre, workers e runners); a escrita em SQLite era de um escritor só e vários blocos de código dependem disso (`BEGIN IMMEDIATE` → ler, decidir, escrever); o CRM guarda dados pessoais cifrados por registro; nenhum segredo entra no repositório.

## Goals / Non-Goals

**Goals:**
- Postgres como banco de produção de **todos** os dados da plataforma, incluindo CRM, com comportamento idêntico ao do SQLite (ver specs `postgres-metadata-backend`).
- Migração de dados verificável e reversível (`postgres-migration`) e prova ampla de correção (`migration-verification`).
- Deploy do zero repetível, com um comando, que cria o banco, o esquema e o primeiro administrador.

**Non-Goals:**
- Réplicas de leitura, particionamento por tenant, pgbouncer, multi-região. O banco escala na vertical primeiro.
- Reescrever consultas para aproveitar recursos específicos do Postgres (JSONB, índices parciais novos). O SQL continua portável.
- Remover o SQLite: ele fica como modo de desenvolvimento e de testes de unidade.
- Migrar o output dos sites para object storage (já coberto por `plan-scale-out`, grupo 3).

## Decisions

### D1 — Um único ponto de acesso, driver libpq direto
Todo SQL passa por `store::Stmt`; o que difere entre motores vira função em `store::sql` (agora, intervalos, upsert, `LIKE`/`ILIKE`, blob vazio, idade em segundos, comparação de data com parâmetro). `tests/test_store_boundary.py` falha se alguém chamar a API de um driver fora de `store.h`.
*Alternativas:* libpqxx (mais conveniente, mas esconde parâmetros/estado de transação que precisamos controlar e adiciona dependência); manter sqlite_orm com um dialeto Postgres (não existe suporte oficial); portar para um ORM C++ maior (reescrita desproporcional).

### D2 — Escrita serializada por lock consultivo global
`begin_write()` no Postgres abre a transação e pega `pg_advisory_xact_lock` único; o lock cai no COMMIT/ROLLBACK, inclusive se o processo morrer. Isso preserva exatamente a semântica do `BEGIN IMMEDIATE` do SQLite e mantém corretos, sem reescrever, os 22 blocos "ler-decidir-escrever" (cadeias de auditoria, claim de job, leases, rate bucket).
*Custo:* escritas transacionais ficam serializadas no cluster inteiro, como já eram. Leituras e escritas simples fora de transação não são afetadas.
*Alternativas:* `SELECT ... FOR UPDATE` por recurso e `SKIP LOCKED` na fila (melhor vazão, mas exige revisar cada bloco e provar de novo cada invariante; fica como otimização medida, não como requisito).

### D3 — Savepoint por comando dentro de transação
No SQLite um comando que falha (ex.: chave duplicada tratada pelo código) não aborta a transação; no Postgres aborta. Dentro de transação, cada comando de escrita roda num `SAVEPOINT` liberado no sucesso e revertido na falha. Fora de transação não há custo.
*Alternativa:* reescrever os pontos que toleram falha para `ON CONFLICT DO NOTHING` (mais rápido, mas espalha o risco por dezenas de pontos).

### D4 — Esquema vem do SQLite vivo, criado uma vez
`edge_host --init-schema` aplica as migrações e sementes num SQLite temporário, exatamente como em produção, e `pg_migrate.py backfill` traduz o DDL (identity, tipos, defaults, triggers de imutabilidade em plpgsql) e copia os dados sob lock global, gravando uma tabela marcadora. O edge em Postgres **recusa iniciar** se houver migração pendente; novas migrações entram pelo mesmo passo (`pg_migrate.py migrate`), nunca implicitamente por vários nós. As tabelas do `repo.h` têm o DDL embutido, idêntico ao que o sqlite_orm gerava, para que o esquema novo e o antigo sejam o mesmo.
*Alternativas:* manter arquivos de migração em dois dialetos (divergem com o tempo); traduzir em C++ no startup (cada nó tentaria aplicar).

### D5 — Conexão por processo, reaberta após `fork()` e após queda
Cada `Conn` guarda o `pid` que a abriu; após `fork()` o filho abre a sua e nunca fecha nem usa o socket herdado. Antes de cada comando fora de transação, uma conexão que perdeu o estado é refeita (`PQreset`); dentro de transação a queda aborta a transação inteira e o erro sobe como erro controlado (HTTP 503 com `Retry-After`), sem escrita parcial. Há `connect_timeout`, `keepalives` e `statement_timeout` configuráveis.

### D6 — CRM no banco central, isolado por site
As tabelas `records` e `rec_index` de cada arquivo de site viram `crm_records` e `crm_rec_index`, com `site_domain` na chave primária (`(site_domain, id)`), e `crm_audit`, `crm_forms` e `crm_sites` (que já são centrais) permanecem. A cifragem por registro não muda (AES-256-GCM, chave por site embrulhada pela chave mestra); o `AAD` já inclui o domínio, então um registro copiado para outro site não decifra. Como tudo passa a ser uma transação do mesmo banco, **a auditoria e o registro entram atomicamente** (hoje eram dois bancos: "auditar primeiro, depois gravar"). A exclusão do site apaga `crm_records`/`crm_rec_index` e a chave por `site_domain` e mantém `crm_audit`. As consultas específicas de SQLite do CRM (`hex(substr(...))`, `ORDER BY rowid`) ganham equivalentes em `store::sql`.
*Alternativa:* deixar os arquivos por site em SQLite. Mantém a perda de disco e o limite de um nó para os dados mais sensíveis, o que contraria o objetivo de "migrar tudo".
*Risco:* o volume de registros de CRM cresce no banco central; mitigado por índice `(site_domain, created_epoch)`, retenção já existente por `expires_at` e medição no teste de volume.

### D7 — Virada com congelamento curto de escrita, sem dupla escrita
A virada é: drenar tráfego de escrita (modo somente leitura por flag, segundos a poucos minutos) → `backfill` → `verify` obrigatório → trocar `METADATA_BACKEND` → liberar. O SQLite de origem fica intacto e é o caminho de volta (`reverse` reconstrói um SQLite novo a partir do Postgres). **Isto substitui a dupla escrita da change `plan-scale-out` (tarefa 2.5).**
*Por quê:* dupla escrita em ~100 pontos de SQL e 22 transações não é atômica, exigiria fila de reconciliação e dobraria a superfície de bug exatamente onde o risco já é maior; com o volume atual a janela de congelamento mede-se em segundos e é verificável em ensaio.
*Alternativa:* dupla escrita com leitura do SQLite e verificação por amostragem (zero janela, muito mais código e falhas silenciosas possíveis). Fica como plano B se o ensaio mostrar janela inaceitável.

### D8 — Prova em camadas, com o Postgres real
(1) Testes de unidade dos helpers de dialeto, com saída executada no Postgres; (2) suíte completa nos dois motores, schema isolado por processo (`pg_edge_wrapper.sh`) e um shim (`tests/pgshim`) que redireciona os testes que abrem o SQLite direto para o schema do edge; (3) fidelidade de dados com valores adversariais e volume de 100 mil linhas; (4) concorrência com vários processos e dois nós; (5) injeção de falha com o Postgres parando, reiniciando e conexão caindo; (6) ensaio do deploy do zero em contêineres, com reinício total e verificação de persistência. Cada camada vira um alvo no CI; o portão de release exige as duas suítes verdes. Resultados vão para `docs/postgres-migration-report.md`.

### D9 — Backup por dump verificado por restauração
`pg_dump` consistente em intervalo configurável, retenção como hoje, verificação restaurando o dump mais novo num banco temporário e comparando contagens por tabela, e um ensaio de restauração com tempo medido (RTO) e perda máxima (RPO) documentados. O backup do arquivo SQLite continua para o modo de desenvolvimento.

## Risks / Trade-offs

- [Tipagem estrita do Postgres expõe SQL que o SQLite aceitava] → a suíte completa no Postgres é portão; o log do servidor de teste é lido a cada rodada e qualquer `ERROR:` que não seja esperado derruba a verificação.
- [Lock global limita escritas transacionais] → mesma capacidade de antes; medir no teste de volume e de concorrência; otimização por recurso só com número que a justifique.
- [Conexões por processo esgotam `max_connections`] → contar conexões (master + 4 workers + runners + threads) e documentar o tamanho; alerta em 70/85/95% do limite.
- [Cópia com dados em movimento] → leitura em um snapshot único da origem; a virada congela escrita e o `verify` é obrigatório.
- [Rollback depois de escrever no Postgres perderia dados] → `reverse` reconstrói o SQLite a partir do Postgres; testado ida e volta; origem preservada até confirmação.
- [Dados pessoais do CRM em banco central] → cifragem por registro inalterada, TLS na conexão, credenciais fora do repositório, acesso apenas pela rede interna, backups cifrados; teste de que nenhum valor em claro é armazenado.
- [Diferença de comportamento em `LIKE`, ordenação e arredondamento de `REAL`] → `ILIKE` via helper, `ORDER BY` explícito em toda lista paginada, comparação numérica com tolerância apenas onde o tipo é ponto flutuante.
- [Deploy do zero só funciona na máquina de quem escreveu] → o ensaio roda em contêineres limpos, sem artefatos locais, e é executado no CI.

## Migration Plan

1. **Fechar a paridade**: zerar as falhas da suíte no Postgres (inclui corrigir o que o log do servidor mostrar), robustecer conexão (D5) e provar concorrência/falhas.
2. **Mover o CRM** para o banco central (D6) e migrar os arquivos existentes com a mesma ferramenta de cópia/verificação.
3. **Backup/restauração** do Postgres (D9) e CI com os dois motores.
4. **Deploy do zero** em contêineres: `postgres` → `schema-init` (idempotente) → `edge` → `caddy`, com o ensaio automatizado.
5. **Ensaio de migração** com cópia dos dados reais: medir cópia, verificação e congelamento; registrar.
6. **Virada** seguindo o runbook (congelar → copiar → verificar → trocar → liberar → observar). Manter o SQLite intocado por um período de observação.
- **Rollback:** antes de liberar escrita, voltar a flag para `sqlite` (origem intacta). Depois de escrever no Postgres, `reverse` para um SQLite novo e subir nele. Cada passo do runbook indica o ponto sem retorno e o que checar antes dele.

## Open Questions

- Tamanho do congelamento aceitável na virada de produção (define se D7 basta ou se o plano B entra): decidir com o número do ensaio.
- Onde guardar os backups do Postgres (disco da VPS, object storage ou ambos): não muda specs nem tarefas, só configuração.
