## Why

Webhook da Stripe, reconciliação, atualização do selo, relatórios mensais, reconstrução da galeria e fila de re-render só escrevem linhas soltas na saída padrão. Se a Stripe falhar por horas, se eventos ficarem pendentes ou se relatórios falharem em série, ninguém é avisado, e a plataforma já tem um spec e um endpoint de métricas que esses fluxos não usam.

## What Changes

- Contadores no endpoint de métricas: eventos do webhook por resultado (aplicado, duplicado, inválido, pendente), chamadas à Stripe por resultado, relatórios enviados e falhos, itens de `site_refresh` pendentes e falhos.
- Medidores de idade: eventos pendentes mais antigos, última reconciliação bem-sucedida, última passada de relatórios.
- Regras de alerta documentadas (por exemplo, evento pendente há mais de 1 hora) e verificação no comando `verify` do script de deploy.

## Capabilities

### New Capabilities

- `billing-growth-observability`: Torna visíveis as falhas dos fluxos de cobrança e crescimento.

### Modified Capabilities

(nenhuma)

## Impact

- `edge-host/src/api.h` (métricas), `stripe.h`, `reports.h`, `routes.h`, `ops/DEPLOY.md`, `ops/setup-and-deploy.sh`, `tests/`.
