# Capacidade medida

Relatório da change `plan-scale-out` (grupo 1). Cada número vem de `tests/bench/capacity_bench.py`, rodado no hardware
indicado, com a versão e a data. **Estes números são do notebook de desenvolvimento, não da VPS de referência**: servem
de piso para planejar e de referência de método. Antes de oferecer limites de plano, rode o mesmo script na VPS de
produção e substitua a tabela (veja "Como atualizar").

## Condições da medição

| Item | Valor |
|---|---|
| Hardware | Intel Core i7-13620H, 16 núcleos lógicos, 15,7 GB de memória, kernel 7.0.0-38 |
| Versão | edge-host de 2026-11-02 (4 workers + 2 runners, SQLite em WAL), Python 3.12.3 |
| Data | 2026-11-02 |
| Carga | 64 conexões simultâneas por cenário, 6 s, gerada na mesma máquina (loopback), 8 processos asyncio |
| Limites de taxa | desligados (`EDGE_RATE_LIMIT_MAX=0`), para medir o servidor e não o limitador |

## Resultados

| Cenário | req/s | p50 ms | p95 ms | p99 ms | Erros | CPU do edge (núcleos) | RSS do edge (MB) |
|---|---|---|---|---|---|---|---|
| Página estática (3,1 KB) | 47 760 | 1,27 | 1,85 | 2,01 | 0 | 2,68 | 46,6 |
| Arquivo estático de 100 KB | 36 019 | 1,66 | 2,54 | 2,69 | 0 | 2,71 | 46,6 |
| API autenticada (`GET /api/me`) | 1 104 | 58,4 | 59,99 | 61,14 | 0 | 3,99 | 49,0 |
| Página estática com 31 sites em disco | 47 704 | 1,28 | 1,86 | 1,99 | 0 | n/d | n/d |

- **Fila de geração**: 20 pedidos de re-renderização de um site pequeno terminaram em 1,0 s (≈1 190 jobs/min com 2
  runners). O tempo cresce com o tamanho do site; o teto real é `JOB_QUEUE_MAX` (padrão 100).
- **Sites**: criar um site leva ≈0,08 s e ocupa ≈15,5 KB em disco (template `salon`, sem imagens enviadas). Memória
  parada do edge: 36,8 MB; depois da carga e de 31 sites, 52,1 MB (7 processos).
- **O gargalo da API autenticada é a verificação do token** (SHA-512 crypt a cada pedido, de propósito): ≈1 100 req/s
  usando os 4 workers por completo. Páginas estáticas não passam por isso e são ordens de grandeza mais rápidas.

## Limites operacionais (como ler)

| Recurso | Teto medido nesta máquina | Sinal e alerta |
|---|---|---|
| Servir sites estáticos | ≈36 000–48 000 req/s por nó, p99 abaixo de 3 ms | `superserver_saturation_ratio{resource="cpu"}` |
| API autenticada | ≈1 100 req/s por nó | `cpu`, e latência p95 > 100 ms |
| Geração de sites | ≈1 190 jobs/min (site pequeno), fila máx. `JOB_QUEUE_MAX` | `generation_queue` |
| Sites por nó | limitado por disco: ≈15,5 KB por site sem imagens (milhares cabem em 100 MB); imagens enviadas dominam | `disk` |
| Memória | ≈50 MB para o edge; o resto é do sistema | `memory` |

Os valores de plano (`limits_json`) devem ficar **abaixo** destes tetos com folga: o relatório diz o que uma máquina
aguenta, não o que se promete a cada cliente. Em VPS pequena (1 a 2 núcleos) divida os números de req/s pelo número de
núcleos da VPS em relação aos 16 daqui, como primeira estimativa, e meça de verdade antes de publicar um limite.

## Sinais de saturação e alertas

`/metrics?format=prometheus` expõe `superserver_saturation_ratio{resource=...}` para `generation_queue`, `disk`, `cpu`
(carga média por núcleo) e `memory`, mais `superserver_draining` e `superserver_jobs_queued`. As regras de alerta em
70, 85 e 95% estão em `ops/alerts/capacity.rules.yml` (versionadas com o deploy; carregue em `rule_files` do Prometheus).

## Degradação graciosa

Validada por `tests/test_scale_out.py::DegradationTests`: com a fila cheia, o pedido de geração recebe `503` com
`Retry-After: 30`; os sites já publicados continuam respondendo `200`; quando a pressão passa, o mesmo pedido volta a ser
aceito sem reiniciar. A fila cheia e o `429` do limitador protegem as operações caras, não o serviço de arquivos.

## Como atualizar

```
python3 tests/bench/capacity_bench.py --seconds 10 --concurrency 128 --sites 100 --json /tmp/bench.json
```

Rode em hardware de referência parado, com o edge compilado em Release. Copie a tabela para este arquivo com o
hardware, a versão e a data. **Reexecute antes de um release que mude o atendimento de pedidos ou a renderização** e
registre o resultado aqui no mesmo commit (tarefa 1.5).

## O que este relatório não cobre

- A VPS de referência de produção (ainda sem medição) e tráfego de rede real: a carga aqui passa por loopback.
- Sites com muitas imagens enviadas e páginas dinâmicas (formulários do CRM): o custo de gravação do CRM por site não foi
  medido em carga.
