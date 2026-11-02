## Context

Analytics (`analytics.h`), formulário de contato (`lead-capture`), e-mail transacional e fila de jobs (`jobs.h`) já existem. Ver proposal.md.

## Goals / Non-Goals

**Goals:** relatório útil, leve, sem rastreamento extra, enviado uma vez por mês.
**Non-Goals:** dashboards por e-mail em tempo real, relatórios personalizados.

## Decisions

### D1 — Agregação a partir dos dados existentes
Consultar contagens do mês anterior (UTC) já guardadas pelos analytics e os contatos recebidos. Sem nova coleta.

### D2 — Envio idempotente por site e mês
Chave `(site, ano-mês)` em tabela `report_sends`; o job pode reexecutar sem duplicar. Falhas entram na fila com retentativas.

### D3 — Opt-out por token assinado
Link de descadastro com token assinado por site, sem exigir login; a preferência fica no site.

### D4 — Sem dados, sem e-mail
Site sem visitas e sem contatos recebe uma versão curta com dicas, no máximo uma vez a cada 3 meses, para não virar spam.

## Risks / Trade-offs

- [Entrega em spam] → usar o remetente já autenticado (SPF/DKIM do transacional).
- [Volume mensal em pico] → envio em lotes com taxa limitada pela fila.

## Migration Plan

Aditivo; flag `SITE_REPORT_ENABLED=false`; primeiro envio manual de teste ao administrador. Rollback desligando a flag.
