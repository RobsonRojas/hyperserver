## Why

Os templates `real-estate` e `salon` já definem segmentos claros. Páginas públicas de SEO por segmento, mais guias para o dono do negócio (Google Meu Negócio, WhatsApp, Instagram), atraem exatamente o público-alvo por busca orgânica, sem custo de mídia.

## Changes

- Páginas públicas por segmento (imobiliária, salão, …) com proposta de valor, exemplos e chamada para criar o site.
- Seção de guias práticos (Google Meu Negócio, WhatsApp, Instagram) em português.
- Galeria de sites publicados, somente com autorização do dono (opt-in), com link para o site.
- Metadados de SEO, `sitemap.xml` e dados estruturados próprios dessas páginas.

## Capabilities

### New Capabilities

- `segment-landing-pages`: páginas de segmento, guias e galeria opt-in.

### Modified Capabilities

(nenhuma)

## Impact

- Novo conteúdo estático gerado a partir de `templates/catalog.json`; rotas públicas no host principal; opt-in de galeria no editor/configuração do site (`site.gallery.optin`).
- Reaproveita `seo.py`. Sem novas dependências.
- LGPD: só entram na galeria sites com consentimento explícito, revogável.
