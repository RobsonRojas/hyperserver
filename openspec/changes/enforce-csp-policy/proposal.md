## Why

A política de segurança de conteúdo está em modo somente relatório (`CSP_ENFORCE=false`) e não há onde ver os relatórios nem prazo para aplicar. Enquanto isso, ela não protege nada. Os sites aceitam `unsafe-inline` em scripts e estilos, e a política dos sites agora também permite GTM e Pixel.

## What Changes

- Receber relatórios de violação em um endpoint próprio, com limite de taxa e contagem por diretiva, sem gravar dados pessoais.
- Reduzir `unsafe-inline` nos sites: o motor passa a gerar scripts e estilos como arquivos ou com `nonce`/hash.
- Plano de ativação em etapas, com critério de saída (zero violações novas por 7 dias) e reversão por variável.

## Capabilities

### New Capabilities

- `csp-enforcement`: Transforma a CSP de relatório em proteção aplicada, com evidência de que não quebra os sites.

### Modified Capabilities

(nenhuma)

## Impact

- `edge-host/src/api.h`, nova rota de relatório, `ai-landing-engine` (geração sem inline), `ops/PRODUCTION_PENDING.md`.
