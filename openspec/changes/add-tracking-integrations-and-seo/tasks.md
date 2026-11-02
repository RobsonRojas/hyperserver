## 1. Configuração e validação

- [ ] 1.1 `tracking.py`: validação dos IDs (GTM e Pixel), normalização e rejeição de marcação; flag `TRACKING_ENABLED`
- [ ] 1.2 Gravação em `site.tracking` por CLI `tracking-set` (re-render atômico) e leitura em `settings-get`
- [ ] 1.3 API do edge `GET/POST /api/sites/{domínio}/tracking` restrita ao dono

## 2. Snippets e consentimento

- [ ] 2.1 Carregador com consentimento (`localStorage`), aviso em português acessível, GTM e Pixel só depois do aceite
- [ ] 2.2 Eventos: `PageView` e `Lead`/`generate_lead` no envio do formulário
- [ ] 2.3 Sem ID, nenhuma alteração no HTML; CSP com os domínios necessários quando houver ID

## 3. SEO em todas as páginas

- [ ] 3.1 Título único por página (`Item — Site`), `lang`, e fallback de descrição
- [ ] 3.2 Overrides por página em `site.seo.pages` (título, descrição, imagem, `noindex`) com validação de limites
- [ ] 3.3 `noindex` com meta robots e fora do `sitemap.xml`
- [ ] 3.4 API e CLI de SEO por página (`seo-set` estendido)

## 4. Painel

- [ ] 4.1 Seção "Rastreamento" na tela do site: IDs, validação e aviso sobre consentimento
- [ ] 4.2 "SEO" por página no editor: campos, contadores, aviso de títulos duplicados e pré-visualização Google/compartilhamento

## 5. Validação

- [ ] 5.1 Testes do motor: snippets, validação, ausência sem ID, títulos únicos, overrides, `noindex` e sitemap
- [ ] 5.2 Teste de navegador: nenhum pedido ao GTM/Pixel antes do aceite, carga depois do aceite, recusa
- [ ] 5.3 Testes do edge: dono, valores inválidos, flag desligada
- [ ] 5.4 Documentar em `ops/DEPLOY.md` e na lista de subprocessadores do dono do site
