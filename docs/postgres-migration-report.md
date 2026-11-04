# Relatório de verificação: SQLite → Postgres

Gerado por `ops/migration_report.py` a partir dos logs de uma rodada de verificação. **Nenhum número foi digitado à mão.**

- Data: 2026-11-03 23:31
- Commit base: `722c4ed` **com alterações ainda não commitadas** (o trabalho desta change está no working tree)
- Ambiente: o notebook de desenvolvimento, Postgres 17 em contêiner local, tudo na mesma máquina (sem rede entre app e banco).
- **Isto não é produção.** Tempos e vazões mudam com rede, disco e dados reais; o ensaio com a cópia dos dados reais (tarefa 9.3) e a virada (9.4) continuam por fazer.

## 1. Suítes

| Conjunto | Testes | Tempo | Resultado | Pulados |
|---|---|---|---|---|
| Plataforma inteira, edge em SQLite | 412 | 363 s | OK | 1 |
| Plataforma, edge em Postgres (parte 1: `test_[!p]*`) | 311 | 254 s | OK | 1 |
| Plataforma, edge em Postgres (parte 2: `test_p[!g]*`) | 63 | 26 s | OK | 0 |
| Ferramentas de migração, fidelidade, volume, falhas, backup, somente leitura | 48 | 142 s | OK | 0 |
| Deploy (scripts, inclui o passo do banco em Postgres) | 22 | 113 s | OK | 0 |
| Testes C++ (`ctest`, inclui o backend Postgres e a trava somente leitura) | 100% tests passed, 0 tests failed out of 14 | | | |

- Log do servidor Postgres (f_pga.log): postgres log: no unexpected errors
- Log do servidor Postgres (f_pgb.log): postgres log: no unexpected errors

## 2. Volume e restauração (impressos pelos próprios testes)

```
volume: 300000 rows in the largest tables (600000 rows total): copy 2.9 s, verify 11.7 s, reverse 9.8 s, peak child RSS 36 MB
restore drill: RTO 0.8 s (disaster to first successful login), data written after the dump is lost (here 0.2 s old)
```

## 3. Ensaio de deploy do zero

```
== 1. clean start: build the image, empty volumes, postgres -> schema-init -> edge (0 s since start)
  ok    image built in 57 s
  ok    edge answers /healthz after 8 s
  ok    schema-init finished successfully
  ok    schema has 60 tables
  ok    the platform stores nothing in a local SQLite file
  ok    migrations recorded in Postgres
== 2. journeys (65 s since start)
  ok    first administrator exists and logs in
  ok    sign up
  ok    login
  ok    create a site (rehearsal-site-u2)
  ok    the generated site is served
  ok    bind a custom domain (pending verification)
  ok    queue a generation job
  ok    the job ran to completion on a runner
  ok    admin action (plan) is audited
  ok    audit chain intact
  ok    enable the CRM
  ok    create a CRM form
  ok    billing webhook endpoint answers (400; no provider is configured)
  ok    metrics expose the database connections
== 3. restart every service; the data must survive (68 s since start)
  ok    edge back after a full restart in 1 s
  ok    users, sites and audit rows are all still there
  ok    the account created before the restart still logs in
  ok    the site is still served
== 4. the database restarts under a running platform (70 s since start)
  ok    during the outage a request gets a controlled 503
  ok    the platform recovered without being restarted
== 5. re-running the schema step, and a second node on the same database (74 s since start)
  ok    schema-init a second time changes nothing
  ok    no data touched by the second schema-init
  ok    a second node answers a login created through the first
== result (77 s since start)
total 77 s
REHEARSAL PASSED
```

## 4. O que NÃO foi provado

- Nada foi executado em produção, nem com dados reais.
- Sem Caddy/TLS, Stripe real, LLM real e DNS no ensaio de deploy; sem balanceador e sem mais de um servidor físico.
- A "máquina limpa" é este notebook, com cache de camadas do Docker e imagens de base presentes.
- Os números de vazão e de tempo de cópia são de um ambiente pequeno e local.
