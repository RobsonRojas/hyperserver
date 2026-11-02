## 1. Limits

- [x] 1.1 Limite por usuário nas rotas que chamam a Stripe (`BILLING_RATE_SCALE`, padrão 0,3)
- [x] 1.2 Limite por usuário nas gravações que re-renderizam o site (`SETTINGS_RATE_SCALE`, padrão 0,5)
- [x] 1.3 `429` com `Retry-After`

## 2. Tests

- [x] 2.1 Acima e abaixo do limite, e outro usuário não é afetado (edge com o limite padrão)

## 3. Config

- [x] 3.1 Variáveis em `.env.example` e `ops/DEPLOY.md`
