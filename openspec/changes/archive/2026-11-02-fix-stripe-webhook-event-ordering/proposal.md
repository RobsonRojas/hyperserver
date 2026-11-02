## Why

O webhook da Stripe resolve a conta de um evento de fatura ou de assinatura apenas pela assinatura já gravada localmente. Se `invoice.paid` ou `customer.subscription.updated` chegar antes de `checkout.session.completed`, a conta não é encontrada, o evento é marcado como aplicado e a informação se perde. A fatura paga some do histórico e o gancho de indicação e de afiliado não dispara.

## What Changes

- Resolver a conta também pelo cliente Stripe (`customer`) e pelos metadados `account_id` do objeto, buscando o objeto atual na Stripe quando preciso.
- Nunca marcar como aplicado um evento cuja conta não foi resolvida: ele fica pendente e a Stripe reenvia; um job de varredura reprocessa pendentes antigos.
- Teste com eventos fora de ordem (fatura antes do checkout, atualização antes da criação).

## Capabilities

### New Capabilities

- `stripe-event-resolution`: Garante que eventos da Stripe nunca se percam por chegarem em ordem inesperada.

### Modified Capabilities

(nenhuma)

## Impact

- `edge-host/src/stripe.h` (`process_event`), `billing_events`, testes em `tests/test_stripe.py`.
