## 1. Resolution

- [x] 1.1 Resolver a conta pelo cliente e pelos metadados depois de buscar a assinatura na Stripe
- [x] 1.2 Não marcar como aplicado o evento sem conta resolvida; responder 503

## 2. Sweep and visibility

- [x] 2.1 Varredura que reprocessa eventos pendentes há mais de 1 hora e limita a 5 tentativas (diária e em `POST /api/admin/billing/reconcile`)
- [x] 2.2 Eventos pendentes aparecem como "(pendente)" no detalhe da assinatura do administrador

## 3. Tests

- [x] 3.1 Fatura antes do checkout
- [x] 3.2 Atualização antes da criação
- [x] 3.3 Conta desconhecida fica pendente, aplica na reentrega e é abandonada na quinta tentativa; varredura de evento antigo
