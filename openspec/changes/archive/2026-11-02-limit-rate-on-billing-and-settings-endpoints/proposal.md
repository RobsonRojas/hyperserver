## Why

As rotas novas de cobrança e de configuração por site não têm limite de taxa. `POST /api/billing/checkout`, `/portal` e `/subscription/*` chamam a Stripe; as de tracking, compartilhamento, SEO e relatório disparam processos Python e re-render do site. Um usuário autenticado pode esgotar a cota da Stripe ou a CPU do servidor com um laço.

## What Changes

- Limites por usuário nas rotas que chamam a Stripe e nas que re-renderizam sites, no mesmo mecanismo `rate_limit_allow` das demais.
- Resposta `429` com `Retry-After`.
- Limites configuráveis por ambiente, com padrões conservadores.

## Capabilities

### New Capabilities

- `endpoint-rate-limits`: Protege a Stripe e o servidor de uso abusivo das rotas novas.

### Modified Capabilities

(nenhuma)

## Impact

- `edge-host/src/routes.h`, `.env.example`, `tests/test_stripe.py`, `tests/test_tracking.py`.
