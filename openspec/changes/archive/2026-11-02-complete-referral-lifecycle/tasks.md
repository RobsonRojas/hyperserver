## 1. Refund

- [x] 1.1 Tratar `charge.refunded` para indicações (`reverse_referral`)
- [x] 1.2 Lançamento de reversão único (índice único em `credits`) e estado `reversed`

## 2. Review

- [x] 2.1 Rotas de administrador para aprovar e recusar, com auditoria (`POST /api/admin/referrals/{id}/approve|reject`)
- [x] 2.2 Tela "Revisões e segurança" no painel com as ações

## 3. Card signal

- [x] 3.1 Guardar o hash do cartão (uma consulta por conta pagante) e marcar `review` quando coincide com o do indicador

## 4. Tests

- [x] 4.1 Estorno, repetição, aprovar, recusar e mesmo cartão (`tests/test_referral.py`, 14 testes)
