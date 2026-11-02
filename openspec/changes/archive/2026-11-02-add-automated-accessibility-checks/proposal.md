## Why

A responsividade e o aviso de cookies prometem acessibilidade (rótulos, foco, alvos de toque), mas nada a verifica automaticamente além dos 44 px. Há riscos concretos: o texto cinza do selo sobre fundo claro, o foco do menu recolhível, o aviso de cookies sobre o conteúdo e o painel com muitos campos sem rótulo associado.

## What Changes

- Rodar uma auditoria automática de acessibilidade (axe-core, versão fixa, servida localmente no teste) nas páginas já cobertas pelo teste de largura, em 375 e 1280 px.
- Corrigir o que a auditoria apontar como grave ou sério nos templates, nas peças injetadas e no painel.
- Falhar o CI em violações novas graves ou sérias, com uma lista de exceções justificadas.

## Capabilities

### New Capabilities

- `accessibility-verification`: Faz a acessibilidade ser verificada e não apenas declarada.

### Modified Capabilities

(nenhuma)

## Impact

- `tests/browser/` (novo `a11y_check.mjs`), templates, `base.css`, painel, CI.
