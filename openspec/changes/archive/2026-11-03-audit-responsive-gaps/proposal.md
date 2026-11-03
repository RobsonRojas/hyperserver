## Why

A change `add-native-responsive-layouts` entregou a base responsiva e um teste em 320, 375, 768 e 1280 px, mas ele só cobre uma amostra de páginas e quatro larguras, em retrato. Desde então entraram telas novas (CRM, assinaturas, afiliados, formulário do CRM nos sites, páginas de segmento) e nada garante que celulares maiores (414 px), tablets pequenos (600 px), tablets (1024 px), telas largas (1920 px) e a orientação paisagem funcionem. Sem medir, qualquer correção seria palpite.

## What Changes

- **Auditoria medida primeiro**: ampliar `tests/browser/responsive_check.mjs` para as larguras 320, 375, 414, 600, 768, 1024, 1280 e 1920 px, mais paisagem em 667x375 e 844x390, cobrindo todas as telas do painel (dono e administrador, inclusive CRM) e uma página de cada template, de cada elemento injetado e do formulário do CRM.
- **Novas verificações**: rolagem horizontal, `viewport`, alvos de toque abaixo de 44 px, texto abaixo de 14 px no corpo, elementos cobertos por selo, aviso de cookies ou botão de WhatsApp fixos, imagens sem proporção, conteúdo cortado e zoom de 200% sem perda de função.
- **Relatório**: o teste grava `docs/responsive-audit.md` com cada falha (página, largura, elemento, medida), para decidir as correções com dados.
- **Correções**: cada falha encontrada é corrigida na origem (CSS base, templates, painel), sem ajuste por site, e entra como regressão no mesmo teste.
- **Sem novas dependências** e sem JavaScript obrigatório nos sites.

## Capabilities

### New Capabilities

(nenhuma)

### Modified Capabilities

- `responsive-layouts`: o requisito de verificação automática passa a cobrir mais larguras, paisagem e novas checagens (texto mínimo, elementos fixos sobrepostos, zoom), e a exigir que toda tela nova do painel esteja na lista verificada.

## Impact

- `tests/browser/responsive_check.mjs` e `tests/browser/run.sh`.
- Possíveis correções em `ai-landing-engine/templates/*/style.css`, a base responsiva compartilhada, `badge.py`, `tracking.py`, `lead_form.py`, `crm_forms.py`, `segment_pages.py` e `admin-panel/index.html` (com o CSS do painel reconstruído).
- `docs/responsive-audit.md` (novo).
