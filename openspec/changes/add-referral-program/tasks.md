## 1. Modelo

- [x] 1.1 Migração: `referral_codes`, `referrals`, `credits` (livro-razão) e flag `REFERRALS_ENABLED`
- [x] 1.2 Geração de código único por usuário (criado no primeiro uso, sem backfill)

## 2. Atribuição e recompensa

- [x] 2.1 Captura de `?ref=` no painel (30 dias) e envio no cadastro
- [x] 2.2 Atribuição imutável no `/api/register`
- [x] 2.3 Recompensa idempotente no primeiro pagamento (gancho `growth::on_invoice_paid` no registro de fatura paga)
- [x] 2.4 Antifraude: autoindicação por e-mail/domínio, teto mensal (`capped`), estado `review`. Fora deste change: fingerprint do cartão e reversão em estorno (o webhook ainda não trata `charge.refunded`)
- [x] 2.5 Desconto do convidado via cupom (`STRIPE_REFERRAL_COUPON`) no checkout e crédito do indicador no saldo do cliente Stripe (melhor esforço)

## 3. Telas e API

- [x] 3.1 `GET /api/referrals` e tela "Indique e ganhe"
- [x] 3.2 `GET /api/admin/referrals` (lista, filtro por estado). Aprovar/bloquear casos em revisão fica para depois

## 4. Validação

- [x] 4.1 Testes: atribuição, recompensa única, autoindicação, teto (`tests/test_referral.py`, 9) e tela (navegador)
- [ ] 4.2 Texto das regras nos termos de uso (documentação em `ops/DEPLOY.md` feita)
