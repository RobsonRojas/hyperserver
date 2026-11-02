## 1. Modelo e aprovação

- [x] 1.1 Migração: `affiliates`, `affiliate_attributions`, `commissions`, `affiliate_payouts`; percentual e prazo vêm de `AFFILIATE_PERCENT` e `AFFILIATE_MONTHS` (sem tabela de versão do programa)
- [x] 1.2 Solicitação (`POST /api/affiliate/apply`) e aprovação/recusa pelo administrador com auditoria

## 2. Atribuição e comissão

- [x] 2.1 Captura do `?aff=` (30 dias) e atribuição única no cadastro; quem já veio por indicação não é atribuído de novo
- [x] 2.2 Comissão idempotente por fatura paga, dentro do prazo, e reversão no evento `charge.refunded`
- [x] 2.3 Recusa de autoatribuição (mesma identidade de e-mail) e de links de afiliado não aprovado

## 3. Telas e fechamento

- [x] 3.1 Tela do afiliado: candidatura, link, indicados, conversões e extrato mensal
- [x] 3.2 Tela de administração: aprovação, fechamento mensal e marcação de pagamento com referência (as taxas são variáveis de ambiente, não editáveis na tela)

## 4. Validação

- [x] 4.1 Testes: aprovação, atribuição, recorrência, estorno, prazo, fechamento (`tests/test_affiliate.py`, 8) e telas (navegador)
- [ ] 4.2 Termos do programa e tratamento fiscal (texto jurídico fora do código; operação documentada em `ops/DEPLOY.md`)
