## Why

A integração com a Stripe só foi exercitada contra um servidor simulado, e nada no comando `verify` do script de implantação confere se ela está configurada de verdade. Erros comuns (chave de modo errado, segredo do webhook trocado, preço inexistente, endpoint inacessível) só aparecem quando o primeiro cliente tenta pagar.

## What Changes

- No `verify`, quando `STRIPE_ENABLED=true`: conferir presença e formato das chaves, coerência entre modo teste e produção, existência de cada `STRIPE_PRICE_*` na Stripe e acessibilidade do endpoint do webhook.
- Teste de contrato opcional contra o modo teste da Stripe, executado manualmente ou em job separado com chave de teste, que exercita checkout, portal, troca e cancelamento.
- Roteiro de homologação com o Stripe CLI documentado.

## Capabilities

### New Capabilities

- `payments-readiness`: Detecta antes do primeiro cliente os erros de configuração da cobrança.

### Modified Capabilities

(nenhuma)

## Impact

- `ops/setup-and-deploy.sh` (`verify`), `ai-landing-engine/stripe_client.py` (comando `check`), `tests/contract/`, `ops/DEPLOY.md`.
