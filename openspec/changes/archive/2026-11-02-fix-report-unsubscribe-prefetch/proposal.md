## Why

O descadastro do relatório mensal age em um `GET`. Antivírus e leitores de e-mail costumam abrir links para inspecioná-los, o que cancela o relatório sem o dono pedir. Hoje não há como saber se o cancelamento foi intencional nem como desfazê-lo pelo mesmo e-mail.

## What Changes

- O link do e-mail abre uma página de confirmação (`GET`, sem efeito) com um botão que faz o cancelamento por `POST`.
- A página de confirmação oferece 'voltar a receber' depois de cancelar.
- Cabeçalho `List-Unsubscribe` com `List-Unsubscribe-Post` (um clique pelo cliente de e-mail) nos relatórios.

## Capabilities

### New Capabilities

- `report-unsubscribe-confirmation`: Torna o cancelamento do relatório intencional e reversível.

### Modified Capabilities

(nenhuma)

## Impact

- `edge-host/src/routes.h` (rota pública), `reports.h`, `ai-landing-engine/mailer.py` (cabeçalhos), `tests/test_site_report.py`.
