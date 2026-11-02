## Why

Boa parte dos visitantes dos sites e dos donos que editam no painel usam smartphone. Hoje os três templates (`landing-page`, `real-estate`, `salon`) não têm nenhuma regra `@media`, as imagens e o menu não se adaptam, e o painel mistura telas feitas para desktop (tabelas largas, grades de três colunas, iframe de 70vh). A responsividade precisa estar na origem do HTML e do CSS gerados, não em ajustes por site.

## What Changes

- **Base responsiva compartilhada**: uma folha de estilo base, incluída em todo render, com abordagem mobile-first, tipografia e espaçamento fluidos, imagens e vídeos que nunca estouram a largura, alvos de toque de pelo menos 44px, respeito a `prefers-reduced-motion` e a áreas seguras do aparelho.
- **Templates**: menu que se recolhe em telas estreitas (sem JavaScript obrigatório, com `<details>`), grade de cards que passa de 1 para 2 e 3 colunas, página de detalhe que empilha imagem e texto, formulário de contato com campos de largura total, e cabeçalho legível em qualquer largura.
- **Elementos injetados**: selo, aviso de cookies, botão de WhatsApp, formulário de leads e páginas de segmento (`/segmentos`, `/guias`, `/galeria`) também se ajustam e não cobrem o conteúdo em telas pequenas.
- **Painel (admin e usuário)**: navegação que vira menu recolhível, tabelas (assinaturas, afiliados, faturas) que rolam dentro do próprio contêiner ou viram cartões, grades que colapsam em uma coluna, editor de conteúdo e pré-visualização empilhados, e botões e campos tocáveis.
- **Garantia contínua**: um teste automatizado verifica, em larguras de 320, 375, 768 e 1280 px, que nenhuma página tem rolagem horizontal e que o `viewport` está presente; novos templates herdam a base e o teste os cobre.

## Capabilities

### New Capabilities

- `responsive-layouts`: comportamento adaptável dos sites gerados, das páginas públicas da plataforma e do painel em telas de 320 px a desktop.

### Modified Capabilities

(nenhuma: a regra passa a ser um requisito novo, que os templates existentes e futuros devem cumprir)

## Impact

- `ai-landing-engine/templates/*/style.css` e `render.py`, `site_render.py` (base compartilhada, `viewport`, menu), `badge.py`, `tracking.py`, `share.py`, `lead_form.py`, `segment_pages.py`.
- `admin-panel/index.html` e demais páginas do painel.
- `tests/browser/` (verificação por largura) e documentação de como criar um template responsivo.
- Sem novas dependências; sem JavaScript obrigatório nos sites.
