## Why

O programa de indicação libera a recompensa no primeiro pagamento, mas não a desfaz se a fatura for estornada, e os casos marcados como `review` (autoindicação suspeita) ficam parados para sempre: não existe ação de administrador para aprovar ou recusar. O spec original prometia reversão em estorno e antifraude por cartão, que ficaram de fora.

## What Changes

- Tratar `charge.refunded` revertendo o crédito do indicador (lançamento negativo no livro-razão) e o estado da indicação.
- Ações de administrador sobre casos em revisão: aprovar (libera a recompensa se já houve pagamento) ou recusar, com auditoria.
- Avaliar o fingerprint do cartão como sinal extra de autoindicação, com uma única consulta à Stripe por conta pagante e guardando só o hash.

## Capabilities

### New Capabilities

- `referral-lifecycle`: Fecha o ciclo de vida da indicação: estorno, revisão e antifraude por cartão.

### Modified Capabilities

(nenhuma)

## Impact

- `edge-host/src/growth.h`, `stripe.h` (evento de estorno), `routes.h` (rotas de administrador), painel (lista de revisão), `tests/test_referral.py`.
