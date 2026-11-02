## Why

As rotas públicas de marketing (`/segmentos`, `/guias`, `/galeria`, `/sitemap-marketing.xml`) são atendidas antes da resolução de domínio próprio. Um cliente com domínio próprio que publique uma página em `/guias/...` ou `/galeria/...` tem o conteúdo trocado pelas páginas da plataforma, e o site dele passa a anunciar a plataforma.

## What Changes

- Servir as páginas de marketing somente nos hosts da própria plataforma (`usuario.`, `admin.`, o host principal), nunca em domínio próprio de cliente.
- Em domínio próprio, esses caminhos seguem para o site do cliente.
- Teste com domínio vinculado a um site que tenha uma página nesses caminhos.

## Capabilities

### New Capabilities

- `platform-page-host-scope`: Limita as páginas de marketing da plataforma aos hosts da plataforma.

### Modified Capabilities

(nenhuma)

## Impact

- `edge-host/src/main.cpp` (ordem das rotas), `growth.h`, `tests/test_segment_pages.py`.
