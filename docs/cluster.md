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
```

Cada nó mantém o **seu** diretório de saída como cache: `sync` baixa o release ativo para uma área de preparo, confere
todos os hashes e troca o diretório de uma vez; se algo não confere, o nó continua servindo o release anterior.

## O que NÃO existe (e por quê)

- **Banco externo (Postgres), dupla escrita, backfill reverso e migração em staging** (tarefas 2.1 a 2.6): exigem trocar o
  acesso a dados de todo o edge (sqlite_orm em ~5 000 linhas de rotas) e um Postgres para testar. `METADATA_BACKEND` com
  qualquer valor que não seja `sqlite` **impede o início**, em vez de rodar em SQLite em silêncio. Sem isso, vários nós
  só compartilham o banco se ele ficar em disco compartilhado confiável com travas de arquivo (NFS não é recomendado).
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
