## Why

Contadores, designers, freelancers e consultores atendem muitos pequenos negócios e são um canal de distribuição de boa margem. O modelo de agências (`add-billing-and-reseller`) cobre revenda com sub-contas; falta um programa simples de afiliados com comissão recorrente para quem só indica.

## Changes

- Cadastro de afiliado aprovado por administrador, com link próprio e rastreio de indicados.
- Comissão recorrente sobre as faturas pagas dos indicados, por prazo definido.
- Painel do afiliado: indicados, conversões, comissões e extrato.
- Painel do administrador: aprovação, taxas, fechamento mensal e pagamento manual das comissões.

## Capabilities

### New Capabilities

- `affiliate-program`: afiliados, atribuição, comissão recorrente, extrato e fechamento.

### Modified Capabilities

(nenhuma)

## Impact

- Tabelas `affiliates`, `affiliate_attributions`, `commissions`; reaproveita a atribuição por `?ref=` de `add-referral-program` com namespace próprio de código.
- Gancho no pagamento de fatura (`add-stripe-subscriptions`). Pagamento de comissão é manual nesta fase (sem repasse automático).
- Termos do programa e tratamento fiscal fora do escopo técnico (documentar).
