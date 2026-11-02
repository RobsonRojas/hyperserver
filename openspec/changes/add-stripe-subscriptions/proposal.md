## Why

O sistema já tem planos, assinaturas e limites (`add-billing-and-reseller`, grupos 1 e 3), mas nenhuma forma de o usuário pagar: a troca de plano é manual, feita só por administrador. Sem o pagamento de assinatura via Stripe a plataforma não fatura, e sem telas de gestão nem o usuário nem o administrador conseguem acompanhar a cobrança.

## Changes

- **Pagamento via Stripe**: Checkout hospedado para assinar um plano, webhook autenticado e idempotente que mantém a assinatura local em sincronia, e Customer Portal hospedado para cartão e faturas. Dados de cartão nunca chegam ao servidor.
- **Painel "Minha assinatura" (usuário)**: plano atual, estado, próxima cobrança, uso do ciclo, faturas, assinar, trocar de plano, atualizar cartão, cancelar ao fim do ciclo e reativar.
- **Painel de assinaturas (administrador)**: lista de usuários com plano, estado e vencimento; detalhe com faturas e eventos; ações de conceder/trocar plano, cancelar e reconciliar com a Stripe; filtros por estado (inadimplentes, em trial).
- **Configuração**: `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET`, `STRIPE_PRICE_<plano>` por ambiente, modo teste por padrão, flag `STRIPE_ENABLED` (desligada: tudo continua como hoje).
- Este change implementa o recorte Stripe/cartão do grupo 2 e das telas do grupo 4 de `add-billing-and-reseller`; Pix e revenda ficam lá.

## Capabilities

### New Capabilities

- `stripe-payments`: checkout, webhook idempotente, sincronização e reconciliação de assinaturas com a Stripe.
- `subscription-self-service`: tela do usuário para ver e gerir a própria assinatura, faturas e uso.
- `subscription-admin-panel`: tela do administrador para ver e gerir usuários e suas assinaturas.

### Modified Capabilities

(nenhuma; os requisitos de planos e limites vivem em `add-billing-and-reseller` e ainda não foram arquivados)

## Impact

- `edge-host/src/billing.h`, `routes.h`, `main.cpp`: rotas `/api/billing/*` e `/api/admin/subscriptions*`, webhook `/api/webhooks/stripe`, cliente HTTPS da Stripe, job de reconciliação.
- Migração aditiva: colunas/tabela de espelho Stripe (`provider_customer_id`, `provider_subscription_id`, `cancel_at_period_end`).
- `admin-panel/index.html`: duas telas novas.
- Dependência externa: API da Stripe (subprocessador a listar na política de privacidade). Sem SDK: chamadas REST assinadas.
- `.env.example`, `ops/DEPLOY.md`, testes com Stripe simulada.
