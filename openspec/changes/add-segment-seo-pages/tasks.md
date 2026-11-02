## 1. Conteúdo e geração

- [x] 1.1 Gerador de páginas de segmento a partir de `templates/catalog.json` (`ai-landing-engine/segment_pages.py`, gravação atômica)
- [x] 1.2 Textos das páginas de `real-estate`, `salon` e `landing-page` com chamada para criar site
- [x] 1.3 Guias: Google Meu Negócio, WhatsApp Business e Instagram
- [x] 1.4 Metadados, canonical, dados estruturados e `sitemap-marketing.xml` das páginas (o `seo.py` dos sites dos clientes não foi reaproveitado: ele trabalha sobre páginas de site)

## 2. Galeria

- [x] 2.1 Opt-in por site (`POST/GET /api/sites/{domínio}/gallery`, desligado por padrão) com caixa na tela do site, em vez de campo no editor de conteúdo
- [x] 2.2 Galeria com filtro por opt-in, publicado e não suspenso; revogar remove na hora. Sem miniaturas nesta fase (só título e link)

## 3. Servir e validar

- [x] 3.1 Rotas públicas `/segmentos`, `/guias`, `/galeria` e `/sitemap-marketing.xml` no edge (construção na primeira requisição e a cada mudança de opt-in)
- [x] 3.2 Testes: páginas, sitemap, guias, opt-in e revogação, dono, site suspenso (`tests/test_segment_pages.py`) e gerador (`ai-landing-engine/tests/test_segment_pages.py`)
- [ ] 3.3 Enviar o sitemap aos buscadores (ação manual em produção; documentado em `ops/DEPLOY.md`)
