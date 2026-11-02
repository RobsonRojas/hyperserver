## Context

Faturas e assinaturas existem; o evento de pagamento virá do webhook Stripe. Indicação de usuário comum é outro programa (`add-referral-program`). Ver proposal.md.

## Goals / Non-Goals

**Goals:** comissão recorrente rastreável e auditável, aprovação controlada.
**Non-Goals:** repasse automático (Stripe Connect), comissão em múltiplos níveis, revenda com sub-contas.

## Decisions

### D1 — Afiliado é papel aprovado, separado de agência
Um usuário solicita; o administrador aprova. Código `a-<id>` distinto do código de indicação, para não misturar recompensas. Se um indicado tiver as duas atribuições, vale a primeira.

### D2 — Comissão por fatura paga
Cada fatura paga de um indicado gera um lançamento `commissions` (percentual da versão do programa × valor líquido), por até N meses. Idempotente por fatura; estorno gera lançamento negativo.

### D3 — Fechamento mensal manual
Extrato por mês com total a pagar; o administrador marca como pago (com referência). Sem movimentação financeira automática. *Alternativa:* Stripe Connect — escopo e compliance maiores.

## Risks / Trade-offs

- [Autoindicação] → mesmas regras de identidade do programa de indicação.
- [Comissão sobre fatura estornada] → lançamento de reversão.
- [Tributação] → documentar que é responsabilidade das partes.

## Migration Plan

Aditivo; flag `AFFILIATES_ENABLED=false`. Rollback desligando; lançamentos ficam para o fechamento.
