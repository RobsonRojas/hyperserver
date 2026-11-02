## Why

Quem vê resultado não cancela. Já existem analytics de visitas e o formulário de contato; um relatório mensal por e-mail mostra o valor do site ao dono e reduz o cancelamento.

## Changes

- E-mail mensal automático por site com visitas, páginas mais vistas e contatos recebidos, comparado ao mês anterior.
- O dono pode desligar o relatório (por site) e há link de descadastro no e-mail.
- Envio pelo e-mail transacional existente, com fila e tentativas.

## Capabilities

### New Capabilities

- `site-report-email`: geração e envio do relatório mensal com opt-out.

### Modified Capabilities

(nenhuma)

## Impact

- Job mensal no edge/jobs; leitura de `analytics.h` e do formulário de contato; template de e-mail; campo de preferência por site.
- LGPD: e-mail só ao dono da conta, com base legítima e descadastro de um clique.
