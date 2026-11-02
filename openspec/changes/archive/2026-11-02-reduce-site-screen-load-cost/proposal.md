## Why

Abrir a tela de um site no painel dispara várias chamadas, e três delas (`/tracking`, `/share` e `/seo/pages`) iniciam um processo Python; `/seo/pages` renderiza o site inteiro só para listar títulos. Cada visita à tela custa de um a vários segundos de CPU, e o custo cresce com o número de páginas do site.

## What Changes

- Guardar no banco as configurações pequenas por site (tracking, compartilhamento, relatório, galeria) e ler delas sem processo Python; o motor continua sendo quem valida e publica.
- Calcular a lista de páginas de SEO a partir dos dados do site, sem renderizar, e cacheá-la até a próxima publicação.
- Uma única chamada `GET /api/sites/{domínio}/settings` devolve o conjunto, e o painel passa a usá-la.

## Capabilities

### New Capabilities

- `site-screen-performance`: Torna a abertura da tela do site rápida e proporcional ao necessário.

### Modified Capabilities

(nenhuma)

## Impact

- `edge-host/src/routes.h`, migração para `site_settings`, `ai-landing-engine` (lista de páginas sem render), `admin-panel/index.html`, testes.
