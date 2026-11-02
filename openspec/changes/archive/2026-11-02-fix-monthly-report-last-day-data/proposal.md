## Why

O relatório mensal roda a cada 6 horas e lê só `analytics_daily`. O último dia do mês só entra nessa tabela depois da consolidação de `analytics_events`, que pode rodar depois do primeiro disparo no dia 1. O relatório sai sem o último dia e nunca é corrigido, porque o envio é único por mês.

## What Changes

- Só enviar o relatório de um mês depois de a consolidação ter coberto o último dia, ou somar também os eventos brutos ainda não consolidados.
- Registrar no `report_sends` a data da última consolidação usada.
- Teste com eventos no último dia ainda não consolidados.

## Capabilities

### New Capabilities

- `report-data-completeness`: Garante que o relatório mensal inclua todos os dias do mês.

### Modified Capabilities

(nenhuma)

## Impact

- `edge-host/src/reports.h`, `analytics.h`, `tests/test_site_report.py`.
