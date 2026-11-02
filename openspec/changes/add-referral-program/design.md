## Context

Faturas e assinaturas existem (`add-billing-and-reseller`); o pagamento real virá de `add-stripe-subscriptions`. O cadastro é `/api/register`. Ver proposal.md.

## Goals / Non-Goals

**Goals:** atribuir cada conta nova a um indicador no cadastro; liberar recompensas só após o 1º pagamento; impedir fraude simples.
**Non-Goals:** comissão em dinheiro (ver `add-affiliate-program`), recompensas em múltiplos níveis.

## Decisions

### D1 — Atribuição por código no cadastro
Link `…/?ref=CODIGO` guarda o código (cookie de 30 dias) e o cadastro o envia. Atribuição é imutável após o cadastro. *Alternativa:* cupom digitado no checkout — perde quem não lembra de digitar.

### D2 — Recompensa por evento de pagamento
Ao registrar o primeiro pagamento do convidado, gera-se um lançamento de crédito para o indicador e aplica-se o desconto do convidado. Idempotente por `referral_id`.

### D3 — Crédito como saldo de assinatura
`credits` é um livro-razão (lançamentos positivos e negativos) abatido da próxima fatura via saldo de cliente da Stripe. Sem saque.

### D4 — Antifraude
Marcar autoindicação por e-mail normalizado (caixa, `+tag`, pontos do Gmail) e domínio corporativo do e-mail (provedores públicos ficam de fora). O fingerprint do cartão não entra neste change: exigiria uma consulta extra à Stripe por indicação; teto mensal configurável; casos suspeitos ficam `em_revisao` para o administrador.

## Risks / Trade-offs

- [Contas falsas] → recompensa só após pagamento e teto mensal.
- [Estorno após recompensa] → lançamento de reversão e flag no caso.
- [Regras de publicidade/consumo] → texto claro do programa nos termos.

## Migration Plan

Migrações aditivas; flag `REFERRALS_ENABLED=false` por padrão; rollback desligando a flag (créditos já dados permanecem).
