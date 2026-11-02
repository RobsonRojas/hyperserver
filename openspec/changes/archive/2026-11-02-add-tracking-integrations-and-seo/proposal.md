## Why

Donos de sites precisam medir visitas e campanhas (Google Tag Manager, Meta Pixel) e ser achados nas buscas. Hoje não há como colocar os identificadores de GTM e do Pixel num site sem editar HTML, e o SEO gerado (canonical, descrição, Open Graph, sitemap, robots) só pode ser personalizado no nível do site, não página a página.

## Changes

- **GTM e Meta Pixel por site**: o dono informa só o ID do contêiner (`GTM-XXXXXXX`) e/ou do Pixel (números); a plataforma gera os snippets oficiais em todas as páginas, validando o formato do ID.
- **Consentimento (LGPD)**: os scripts só carregam depois que o visitante aceita; um aviso de cookies simples e acessível é exibido quando há GTM ou Pixel, e a escolha fica no navegador. Sem ID configurado, nada é injetado.
- **Eventos úteis sem código**: `PageView` no Pixel e um evento `generate_lead` / `Lead` quando o formulário de contato é enviado.
- **SEO em todas as páginas**: título único por página, descrição, canonical, Open Graph, Twitter Card, dados estruturados, `lang`, `noindex` para páginas que o dono escolher e sitemap sem páginas `noindex`.
- **Personalização de SEO por página**: título, descrição, imagem de compartilhamento e `noindex` por página (home, catálogo e itens), além das configurações do site que já existem (canonical, verificação, robots).
- **Painel**: seção "Rastreamento" (GTM, Pixel) e "SEO" por página no editor de conteúdo, com contador de caracteres e pré-visualização do resultado no Google e no compartilhamento.

## Capabilities

### New Capabilities

- `site-tracking-integrations`: IDs de GTM e Meta Pixel por site, snippets gerados, consentimento e eventos.

### Modified Capabilities

- `site-analytics-seo`: o requisito de artefatos de SEO passa a cobrir todas as páginas com título único, `noindex` e personalização por página.

## Impact

- `ai-landing-engine`: novo `tracking.py` (snippets e aviso), `seo.py` (overrides por página, `noindex`, sitemap), `site_render.py` e `content_api.py` (campos), CLI de configuração.
- `edge-host`: rotas de leitura/gravação das configurações e, se preciso, ajuste do CSP (hoje em modo report-only) para `googletagmanager.com` e `connect.facebook.net` quando houver ID.
- `admin-panel/index.html`: telas de rastreamento e SEO por página.
- LGPD: GTM e Pixel entram na lista de subprocessadores do dono do site (não da plataforma); texto no aviso e na política.
