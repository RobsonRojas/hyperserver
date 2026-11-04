# Virada do SQLite para o Postgres: runbook

Change `migrate-sqlite-to-postgres`. Este roteiro leva a plataforma de `hosting_admin.sqlite` (+ `crm_data/`) para o
Postgres, com verificação obrigatória e caminho de volta. Ele **não foi executado em produção**: foi ensaiado só em
contêineres de teste (ver `docs/postgres-migration-report.md`). Antes da virada real, faça o ensaio do passo 0 com uma
cópia dos dados reais, no mesmo tipo de máquina, e anote os tempos.

Convenções: `DB` = `/opt/superserver/shared/hosting_admin.sqlite`; `PG_DSN` = a URI do Postgres de produção;
`T0` = início da janela.

## 0. Pré-requisitos (dias antes)

- [ ] Postgres 17 no ar, **só na rede interna**, com TLS (`sslmode=verify-full`), um banco `superserver`, um papel de
      **aplicação** (leitura/escrita) e um papel de **migração** (cria e altera tabelas). Senhas no `edge.env` e em
      `shared/pg-migrate.dsn` (0600), nunca no repositório.
- [ ] Backup do Postgres configurado e **restauração testada** (`ops/backup-postgres.sh`, `ops/verify-backup-postgres.sh`,
      timers `superserver-backup-pg*`). Sem isso não vire.
- [ ] `max_connections` calculado: ~`1 + workers + runners + 5` conexões por nó; alertas de 70/85/95%
      (`ops/alerts/capacity.rules.yml`).
- [ ] Release com este código implantado **em modo SQLite** (nada muda ainda), para que o rollback seja só uma flag.
- [ ] **Duplicatas**: a migração `034_unique_accounts_and_sites.sql` cria índices únicos em `users.username`, `users.email`
      (não vazio) e `user_sites.domain`. Se já houver duplicatas nos dados, ela **falha sem aplicar nada** e nomeia o
      índice. Procure antes:
      ```sql
      select username, count(*) from users group by 1 having count(*) > 1;
      select email, count(*) from users where email <> '' group by 1 having count(*) > 1;
      select domain, count(*) from user_sites group by 1 having count(*) > 1;
      ```
      Resolva (fundir ou renomear com o titular) antes da virada.
- [ ] **Ensaio** (obrigatório, tarefa 9.3): copie `DB` e `crm_data/` para uma máquina igual à de produção e execute os passos 2 a 5
      contra um Postgres descartável. Registre: tamanho dos dados, tempo de `backfill`, de `verify` e de `crm-import`.
      O tempo de **congelamento** (passos 2 a 6) é a soma deles mais a troca.

## 1. Comunicar e conferir

- Avise a janela. O site publicado dos clientes **continua servindo** (é estático); só a escrita na plataforma (login,
  painel, formulários, CRM, cobrança) fica indisponível, com `503` e `Retry-After`.
- Confira espaço em disco para uma cópia do `DB` e do `crm_data/`: `df -h /opt/superserver`.

## 2. Congelar a escrita (T0)

```bash
# modo somente leitura da plataforma (tarefa 9.1): as rotas de escrita respondem 503 + Retry-After
echo "PLATFORM_READ_ONLY=true" | sudo tee -a /etc/superserver/edge.env
sudo systemctl restart superserver-edge
curl -si -XPOST https://usuario.exemplo/api/login | head -1   # 503 esperado
```
Espere os runners terminarem os jobs em andamento (`select count(*) from generation_jobs where status='running'` = 0).

## 3. Copiar

```bash
cd /opt/superserver/current
export PG_DSN='postgresql://migrador@pg.interno/superserver?sslmode=verify-full'
sqlite3 "$DB" "pragma wal_checkpoint(truncate)"          # o WAL entra no arquivo principal
cp "$DB" /var/backups/superserver/pre-cutover.sqlite      # cópia de segurança, nunca apagar sozinha
python3 ops/pg_migrate.py backfill --sqlite "$DB"          # esquema + dados, uma transação, lock global
python3 ops/pg_migrate.py migrate --migrations edge-host/migrations --seeds edge-host/seeds
python3 ops/pg_migrate.py crm-import --crm-dir /opt/superserver/shared/crm_data   # se houver CRM antigo
```
`backfill` só diz "complete" depois de confirmar o `COMMIT`. Se disser "already applied", o Postgres já tem os dados de
uma tentativa anterior: **pare e investigue** (`ss_sqlite_schema` existe); não repita às cegas.

## 4. Verificar (portão)

```bash
python3 ops/pg_migrate.py verify --sqlite "$DB" --prom-file /var/lib/node_exporter/superserver_divergence.prom
```
**Qualquer divergência impede a virada.** Saída `verified: N tables identical` e código 0 são a condição. Em caso de
divergência: não troque a flag; vá ao passo 8 (voltar), reapague o schema do Postgres
(`drop schema public cascade; create schema public;`) e refaça a partir do passo 3 depois de entender a causa.

## 5. Trocar

```bash
sudo sed -i 's/^PLATFORM_READ_ONLY=.*/PLATFORM_READ_ONLY=false/' /etc/superserver/edge.env
printf 'METADATA_BACKEND=postgres\nPG_DSN=%s\n' "$PG_DSN_APP" | sudo tee -a /etc/superserver/edge.env   # papel de aplicação
sudo systemctl restart superserver-edge
curl -fsS http://127.0.0.1:8080/healthz                       # ok
```
O edge **recusa iniciar** se `METADATA_BACKEND` for desconhecido, se o Postgres não responder, ou se houver migração
pendente. Não há queda silenciosa para SQLite.

## 6. Conferir e liberar

- Login do administrador, listagem de sites, um formulário de lead e um do CRM (conferir o registro cifrado:
  `select length(data) from crm_records order by created_epoch desc limit 1`).
- `curl -s :8080/metrics?format=prometheus | grep -E 'db_connection|divergence|jobs_queued'`.
- `journalctl -u superserver-edge -n 100` sem `database unavailable` repetido.
- **T1 = fim do congelamento.** Anote `T1 - T0`.

**Ponto sem retorno simples:** a partir daqui o Postgres recebe escritas que o SQLite não tem. Voltar exige o passo 8-B.

## 7. Observar (24 a 72 h)

Erros 5xx, latência, `superserver_db_connection_ratio`, tamanho do banco, backup verificado (`verify.prom`). **Não apague**
`pre-cutover.sqlite`, `DB` nem `crm_data/` até confirmar estabilidade e a primeira restauração do Postgres.

## 8. Voltar

**A. Antes do passo 5 (ainda sem escritas no Postgres):** basta manter `METADATA_BACKEND` ausente (SQLite), tirar o
congelamento e reiniciar. A origem nunca foi alterada.

**B. Depois do passo 6 (o Postgres já recebeu escritas):** reconstrua um SQLite novo a partir do Postgres:
```bash
sudo systemctl stop superserver-edge
python3 ops/pg_migrate.py reverse --sqlite /opt/superserver/shared/hosting_admin.from-pg.sqlite   # nunca sobrescreve
mv /opt/superserver/shared/hosting_admin.sqlite /opt/superserver/shared/hosting_admin.pre-rollback.sqlite
mv /opt/superserver/shared/hosting_admin.from-pg.sqlite /opt/superserver/shared/hosting_admin.sqlite
sudo sed -i '/^METADATA_BACKEND=/d;/^PG_DSN=/d' /etc/superserver/edge.env
sudo systemctl start superserver-edge
```
O CRM volta como tabelas no SQLite (`crm_records`), não como arquivos por site.

## Duplicate accounts

Ver o pré-requisito sobre duplicatas. Fundir contas é decisão de negócio com o titular; a plataforma não as funde sozinha.

## Registro do ensaio e da virada

| Item | Ensaio | Produção |
|---|---|---|
| Data / versão (commit) | | |
| Tamanho (`DB`, `crm_data/`, linhas) | | |
| `backfill` (s) | | |
| `verify` (s) | | |
| `crm-import` (s) | | |
| Congelamento T1−T0 (s) | | |
| `verify` sem divergência | | |
| Observações | | |
