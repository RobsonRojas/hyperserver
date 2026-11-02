## Context

Existem templates com título em português, `seo.py` (canonical, Open Graph, sitemap) e o host de usuários. Ver proposal.md.

## Goals / Non-Goals

**Goals:** páginas estáticas rápidas, indexáveis e fáceis de editar como conteúdo; galeria com consentimento.
**Non-Goals:** blog completo, CMS, geração de guias por LLM.

## Decisions

### D1 — Conteúdo em arquivos versionados, gerado pelo mesmo motor
Páginas e guias em Markdown/JSON no repositório, renderizados pelo motor para HTML estático e servidos como o restante (compressão e cache já existem). *Alternativa:* páginas dinâmicas no edge — mais código sem ganho.

### D2 — Uma página por segmento do catálogo
Gerada a partir de `catalog.json` (título, descrição) mais campos de marketing. Novo segmento no catálogo gera nova página.

### D3 — Galeria opt-in
Campo `gallery.optin` por site, desligado por padrão, com captura de miniatura e remoção ao revogar. Apenas sites publicados e sem suspensão aparecem.

## Risks / Trade-offs

- [Conteúdo duplicado entre segmentos] → texto próprio por segmento e canonical por página.
- [Site na galeria é suspenso] → galeria filtra por estado em cada geração.
- [Miniaturas desatualizadas] → regeneradas a cada publicação.

## Migration Plan

Aditivo. Publicar páginas, enviar sitemap aos buscadores. Rollback: remover rotas e sitemap.
