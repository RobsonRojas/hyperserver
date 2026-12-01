# Mais de um nó: o que existe e o que falta

Change `plan-scale-out`. O modo de um nó só (SQLite local, diretório local) continua o padrão e **não muda** sem as
variáveis abaixo.

## O que já funciona (testado)

| Peça | Como ligar | Teste |
|---|---|---|
| Drenagem em `SIGTERM`: `/healthz` passa a 503, o pedido em curso termina, o nó sai | sempre; `DRAIN_GRACE_SECONDS` (padrão 0), `DRAIN_TIMEOUT_SECONDS` (30) | `tests/test_scale_out.py::DrainTests` |
| Limite de taxa compartilhado entre nós que usam o mesmo banco | `RATE_LIMIT_BACKEND=db` | `SharedRateLimitTests` |
| Lock por site com lease e fencing token (render e geração) | sempre (tabela `locks`, migração 032) | `edge-host/tests/test_locks.cpp`, `SiteLockTests` |
| O motor recusa a troca do release se o lease não for mais o vigente | automático (variáveis `SS_FENCE_*` que o edge define) | `ai-landing-engine/tests/test_release_store.py::FencingTests` |
| Releases imutáveis com manifesto de hashes, ponteiro `ACTIVE.json` atômico, rollback, poda | `RELEASES_ENABLED=true`, `STORAGE_BACKEND=local\|s3` | `test_release_store.py` |
| Sites **enviados** (upload e edições do agente) também viram release e replicam | `RELEASES_ENABLED=true`; `publish-static` do motor | `tests/test_site_upload.py::TestUploadedSiteReleases`, `ai-landing-engine/tests/test_uploaded_static_agent.py` |
| Excluir um site apaga ponteiro e releases; o `sync` remove o diretório local órfão | `RELEASES_ENABLED=true` no edge | `RemovalAndBackfillTests`, `UploadedSiteReplicationTests` |
| Outro nó serve o release sem o disco do publicador (`release_store.py sync`) | rodar o `sync` em cada nó (cron ou serviço) | `ReleaseTests` |
| Cliente S3 (MinIO, S3, R2) com SigV4, sem dependência | `STORAGE_BACKEND=s3` + `S3_*` | `S3Tests` (inclui o vetor oficial da AWS) |
| Alertas de capacidade e métricas de saturação | `ops/alerts/capacity.rules.yml` | `SaturationMetricsTests` |

### Releases e ponteiro

Cada publicação grava `sites/<domínio>/releases/<id>/files/...` e `manifest.json` (tamanho e SHA-256 de cada arquivo),
**verifica o que foi gravado** e só então move `sites/<domínio>/ACTIVE.json`. Falha em qualquer passo apaga o release
incompleto e deixa o ponteiro onde estava. O ponteiro nunca anda para um token mais antigo que o atual.

```
python3 ai-landing-engine/release_store.py --output ai-landing-engine/output list --site meu.exemplo
python3 ai-landing-engine/release_store.py --output ai-landing-engine/output rollback --site meu.exemplo [--release ID]
python3 ai-landing-engine/release_store.py --output ai-landing-engine/output sync          # em cada nó
python3 ai-landing-engine/release_store.py --output ai-landing-engine/output backfill      # uma vez, na ativação
python3 ai-landing-engine/release_store.py --output ai-landing-engine/output remove --site meu.exemplo
```

Sites de template e sites **enviados** usam o mesmo caminho: o upload grava os arquivos validados num diretório de
preparo, troca o diretório atual de uma vez e publica o release; cada edição do agente faz o mesmo. Excluir um site
remove o ponteiro e os releases, para que ele não reapareça em outro nó.

Cada nó mantém o **seu** diretório de saída como cache: `sync` baixa o release ativo para uma área de preparo, confere
todos os hashes e troca o diretório de uma vez; se algo não confere, o nó continua servindo o release anterior. Se o
ponteiro de um site local sumiu (site apagado), o `sync` apaga o diretório local desse site.

## Postgres (change `migrate-sqlite-to-postgres`)

`METADATA_BACKEND=postgres` põe todos os metadados da plataforma no Postgres. Valor desconhecido, ou Postgres que não
responde na partida, **impede o início** (não há queda silenciosa para SQLite). O esquema é criado uma vez por
`ops/pg_init.sh` (no compose, o serviço `schema-init`); o edge recusa iniciar com migração pendente e novas migrações
entram por `ops/pg_migrate.py migrate`, sob lock global, uma vez por cluster.

| Variável | Para quê |
|---|---|
| `PG_DSN` | URI ou conninfo do libpq. TLS: `?sslmode=verify-full&sslrootcert=...`. Credenciais só no arquivo de ambiente, nunca no repositório |
| `PG_SCHEMA` | schema a usar (padrão: o do usuário). Os testes usam um schema por processo |
| `PG_CONNECT_TIMEOUT` | segundos para conectar (padrão 5); o banco fora do ar falha rápido em vez de pendurar um worker |
| `PG_STATEMENT_TIMEOUT_MS` | tempo máximo por comando (padrão: sem limite) |

Keep-alive de TCP fica ligado (30 s). Cada processo do edge (mestre, workers, runners, threads) tem a sua conexão, e a
conexão é refeita sozinha se cair: uma leitura é repetida, uma escrita fora de transação devolve erro, e uma
transação interrompida **não persiste nada** e faz o resto dos comandos dela falharem até o `commit`/`rollback`.
Requisições durante a queda recebem `503` com `Retry-After: 2`; o serviço volta sem reiniciar.

Capacidade de conexões: o ceiling é o `max_connections` do servidor. O edge expõe `superserver_db_connections`,
`superserver_db_connections_max` e `superserver_db_connection_ratio`; os alertas de 70/85/95% estão em
`ops/alerts/capacity.rules.yml`. Conte cerca de `1 + workers + runners + 5` conexões por nó.

Escritas transacionais são serializadas por um lock consultivo único (`begin_write`), como o escritor único do SQLite.

## O que NÃO existe (e por quê)

- **Dupla escrita**: não existe, por decisão (change `migrate-sqlite-to-postgres`, D7). A virada para o Postgres é com congelamento
  curto de escrita, verificação obrigatória e caminho de volta (`ops/pg_migrate.py reverse`).
- **Cache LRU com leitura direta do storage no edge** (3.3): em vez disso, cada nó materializa o release inteiro no seu
  diretório (`sync`). Serve do disco local (como hoje), e a revalidação do ponteiro é uma leitura pequena.
- **MinIO no compose, balanceador e validação com vários nós reais** (3.5, 5.3): não foram executados nesta máquina.
  Para homologar: suba um MinIO (`docker run -p 9000:9000 minio/minio server /data`), crie o bucket, ponha `S3_*` no
  ambiente e rode `release_store.py` de dois diretórios de saída diferentes.
- **VPS de referência**: `docs/capacity.md` traz a medição do notebook de desenvolvimento, não da produção.

## Reversão

Tudo é opt-in: `RATE_LIMIT_BACKEND=local`, `RELEASES_ENABLED=false` (padrão). Os releases antigos ficam no storage. Os
locks são só uma tabela: remover a linha de um site (`DELETE FROM locks WHERE resource = 'site:<domínio>'`) libera um
lease preso, mas o lease expira sozinho em `JOB_LEASE_SECONDS`.
