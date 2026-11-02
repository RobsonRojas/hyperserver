## 1. Fundação Stripe

- [x] 1.1 Migração aditiva: `provider_customer_id`, `cancel_at_period_end` e recibo da fatura (o preço Stripe vem de `STRIPE_PRICE_<PLANO>`, pois versões de plano são imutáveis)
- [x] 1.2 Configuração (`STRIPE_ENABLED`, chaves, `STRIPE_PRICE_<CODE>`), `.env.example` e falha segura sem chave
- [x] 1.3 Interface `PaymentProvider` e cliente REST da Stripe (form-urlencoded, timeouts, sem log de segredos) com versão simulada para testes

## 2. Checkout e webhook

- [x] 2.1 `POST /api/billing/checkout` (sessão de assinatura) e `POST /api/billing/portal` (Customer Portal)
- [x] 2.2 `POST /api/webhooks/stripe`: assinatura HMAC com tolerância, gravação idempotente em `billing_events`, processamento transacional
- [x] 2.3 Convergência por estado autoritativo e mapeamento de estados Stripe → locais
- [x] 2.4 Falha de pagamento → `past_due` com e-mail; pagamento → `active`
- [x] 2.5 Job diário de reconciliação
- [x] 2.6 Testes: assinatura inválida, duplicado, fora de ordem, Stripe indisponível, ciclo falha→regulariza

## 3. API da assinatura do usuário

- [x] 3.1 `GET /api/billing/subscription` (plano, estado, período, cancelamento, uso) e `GET /api/billing/invoices`
- [x] 3.2 `POST /api/billing/subscription/change`, `/cancel` e `/resume`
- [x] 3.3 Testes de isolamento entre contas e de cada ação

## 4. API administrativa

- [x] 4.1 `GET /api/admin/subscriptions` (busca, filtro por estado, paginação) e `GET /api/admin/subscriptions/{account}`
- [x] 4.2 Ações: conceder/trocar plano (conta sem Stripe), cancelar, sincronizar, todas com auditoria
- [x] 4.3 Testes: 403 para não administrador, recusa de plano manual com Stripe, auditoria

## 5. Telas

- [x] 5.1 "Minha assinatura" no painel: resumo, uso, planos, trocar, cancelar/reativar, cartão, faturas, aviso de pagamento
- [x] 5.2 "Assinaturas" (admin): tabela com busca e filtros, detalhe, ações com confirmação
- [x] 5.3 Checagens de navegador (`tests/browser/`) das duas telas com Stripe simulada

## 6. Operação e validação

- [x] 6.1 Documentar em `ops/DEPLOY.md`: chaves, webhook, modo teste, reconciliação, rollback
- [x] 6.2 Listar a Stripe como subprocessador na política de privacidade
- [ ] 6.3 Rodar a suíte completa e validar em modo teste da Stripe no servidor (suíte local feita; falta o modo teste no servidor)
