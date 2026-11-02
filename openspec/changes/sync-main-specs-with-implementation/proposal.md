## Why

Há cerca de 30 changes ativos em `openspec/changes/`, entre eles os de planos e Stripe, indicação, selo, páginas de segmento, afiliados, relatório, WhatsApp, rastreamento e responsividade, quase todos com as tarefas de código concluídas e apenas as de implantação em aberto. Nenhum foi arquivado, então as specs principais em `openspec/specs/` não têm esses requisitos, e o portão de rastreabilidade do CI, que só olha mudanças nas specs principais, não vê nada. Há ainda divergências entre o que as specs dizem e o que foi feito.

## What Changes

- Corrigir nos changes as divergências conhecidas (por exemplo, antifraude por cartão e reversão em estorno na indicação, `<details>` no menu, `noscript` do GTM) para que o spec descreva o que existe.
- Arquivar os changes concluídos com `/opsx:archive` para sincronizar as specs principais.
- Adicionar a `docs/traceability.md` uma linha por requisito novo, com teste e arquivo.
- Tornar o portão do CI capaz de acusar changes concluídos e não arquivados.

## Capabilities

### New Capabilities

- `specs-traceability`: Mantém as specs principais e a rastreabilidade em dia com o que está implementado.

### Modified Capabilities

(nenhuma)

## Impact

- `openspec/changes/*`, `openspec/specs/*`, `docs/traceability.md`, `ops/check_traceability.py`, `.github/workflows/ci.yml`.
