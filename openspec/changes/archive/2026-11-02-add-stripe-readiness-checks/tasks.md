## 1. Verify

- [x] 1.1 Comando `check` no cliente (somente leitura) e `ops/verify_payments.py`
- [x] 1.2 Seção "payments" no `verify` com PASS, WARN e FAIL (chave e modo, segredo do webhook, preços, rota do webhook, reconciliação)

## 2. Contract tests

- [x] 2.1 `tests/contract/test_stripe_contract.py`: checkout, portal, troca de plano, cancelamento no fim do ciclo, retomada e cancelamento, com limpeza. Escrito mas ainda não executado contra a Stripe real (precisa de chave de teste)

## 3. Docs

- [x] 3.1 Roteiro de homologação com o Stripe CLI em `ops/DEPLOY.md`
