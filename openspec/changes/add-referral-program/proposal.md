## Why

Indicação de quem já usa é o canal de aquisição de menor custo para pequenos negócios, e a plataforma já tem planos, faturas e contas. Hoje não há como um usuário convidar outro nem ser recompensado por isso.

## Changes

- Cada usuário tem um código e um link de indicação.
- Quem chega pelo link ganha desconto no primeiro período; quem indicou ganha crédito de assinatura.
- A recompensa só é liberada quando o convidado paga a primeira fatura.
- Limites e antifraude: teto mensal de recompensas, bloqueio de autoindicação (mesmo e-mail, domínio ou cartão), crédito sem valor em dinheiro.
- Tela "Indique e ganhe" com link, convites e saldo; visão do administrador.

## Capabilities

### New Capabilities

- `referral-program`: código/link, atribuição, recompensa bilateral após o primeiro pagamento, antifraude e telas.

### Modified Capabilities

(nenhuma)

## Impact

- Tabelas `referral_codes`, `referrals`, `credits`; rotas `/api/referrals/*`; atribuição no cadastro (`/api/register`) e no webhook de pagamento (depende de `add-stripe-subscriptions`).
- Painel: tela do usuário e listagem do administrador.
- Termos de uso/LGPD: regras do programa e tratamento do e-mail do indicado.
