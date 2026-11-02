## Why

Os sites também são servidos por caminho (`/site/<domínio>/`) na mesma origem da plataforma, e a escolha de consentimento fica numa chave única (`ss_consent`) no armazenamento do navegador. Aceitar os cookies de um site vale para todos os outros que o visitante abrir na mesma origem, e recusar num site silencia os demais, sem o visitante ter escolhido.

## What Changes

- Escopar a chave por site (`ss_consent:<domínio>`), mantendo a leitura da chave antiga apenas para migrar a escolha do mesmo site.
- Teste de navegador com dois sites na mesma origem.

## Capabilities

### New Capabilities

- `tracking-consent-scope`: Faz o consentimento valer apenas para o site em que foi dado.

### Modified Capabilities

(nenhuma)

## Impact

- `ai-landing-engine/tracking.py` (carregador), `tests/browser/tracking_check.mjs`.
