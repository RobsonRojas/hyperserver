## Context

`subscriptions`, `plans`, `plan_versions`, `invoices`, `payments` e `billing_events` (único por `provider_event_id`) já existem (migração 023). As contas novas recebem o plano interno `legacy`. O painel é um único `admin-panel/index.html` (Vue) e o edge é C++ com SQLite. Ver proposal.md para a motivação.

## Goals / Non-Goals

**Goals:**
- Usuário assina e gere a assinatura sem intervenção humana.
- Estado local converge com a Stripe mesmo com webhooks duplicados, atrasados ou perdidos.
- Administrador enxerga e corrige qualquer assinatura.

**Non-Goals:**
- Pix, boleto, nota fiscal e revenda (seguem em `add-billing-and-reseller`).
- Cobrança por uso (overage).

## Decisions

### D1 — Checkout e Customer Portal hospedados
O servidor cria a sessão (`POST /v1/checkout/sessions`, modo `subscription`) e devolve a URL; cartão e troca de cartão acontecem na Stripe. *Alternativa:* Elements próprio — amplia o escopo PCI sem ganho.

### D2 — Sem SDK, REST direto
O edge já faz requisições de saída (`import_fetch.h`). Um cliente mínimo com `Authorization: Bearer` e corpo `x-www-form-urlencoded`, atrás de uma interface `PaymentProvider` para testes e para um segundo provedor. *Alternativa:* libstripe — não existe oficial em C++.

### D3 — Webhook: verificar, gravar, processar, convergir
Verificar `Stripe-Signature` (HMAC-SHA256, tolerância de 5 min), gravar o evento em `billing_events` antes de processar (duplicado = 200 sem efeito), e ao processar buscar o objeto atual na Stripe em vez de aplicar deltas. Eventos tratados: `checkout.session.completed`, `customer.subscription.created|updated|deleted`, `invoice.paid`, `invoice.payment_failed`. Job periódico (diário) reconcilia as assinaturas ativas.

### D4 — Preço pelo ambiente, plano pelo catálogo
Cada plano pago aponta para um `price_id` da Stripe (`STRIPE_PRICE_<CODE>`). Um plano sem price configurado não pode ser assinado. Estados Stripe mapeiam para os locais: `trialing`, `active`, `past_due`, `canceled`; `unpaid` vira `suspended`.

### D5 — Quem pode o quê
Usuário só vê e altera a própria assinatura (conta do token). Rotas `/api/admin/*` exigem administrador e gravam em `admin_audit`. Mudança de plano é sempre via Stripe quando há assinatura Stripe; a concessão manual do administrador só vale para contas sem ela (cortesia).

### D6 — Telas
"Minha assinatura" fica no menu do usuário; "Assinaturas" no menu do administrador, com tabela paginada, filtros e painel de detalhe. Ações destrutivas pedem confirmação. A UI só reflete o que a API decide.

## Risks / Trade-offs

- [Webhook perdido] → reconciliação diária e botão "Sincronizar com a Stripe" no admin.
- [Segredo vazado] → só em `edge.env`, nunca em logs nem respostas; chave restrita.
- [Stripe fora do ar] → rotas respondem 503 claro; acesso e limites atuais não mudam.
- [Troca de plano com pró-rata] → delegada à Stripe (`proration_behavior`); o local só espelha.

## Migration Plan

1. Migração aditiva, `STRIPE_ENABLED=false`. 2. Modo teste da Stripe com webhook via CLI. 3. Habilitar em produção com um plano. 4. Rollback: desligar a flag; assinaturas locais continuam como estão.
