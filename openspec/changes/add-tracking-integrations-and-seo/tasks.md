## 1. Configuração e validação

- [x] 1.1 `tracking.py`: validação dos IDs (GTM e Pixel), normalização e rejeição de marcação; flag `TRACKING_ENABLED`
- [x] 1.2 Gravação em `site.tracking` por CLI `tracking-set` (re-render atômico) e leitura em `settings-get`
- [x] 1.3 API do edge `GET/POST /api/sites/{domínio}/tracking` restrita ao dono

## 2. Snippets e consentimento

- [x] 2.1 Carregador com consentimento (`localStorage`), aviso em português acessível, GTM e Pixel só depois do aceite
- [x] 2.2 Eventos: `PageView` e `Lead`/`generate_lead`, só quando a plataforma confirma o recebimento do formulário (com rastreamento ativo o formulário é enviado na própria página, em vez de abrir a resposta JSON)
- [x] 2.3 Sem ID, nenhuma alteração no HTML. CSP: os domínios entram na política de todos os sites enquanto `TRACKING_ENABLED` estiver ligado (os cabeçalhos saem antes de se saber o site), e não só nos sites com ID

## 3. SEO em todas as páginas

- [x] 3.1 Título único por página (`Item — Site`), fallback de descrição (a do item, depois a do site). O `lang` (`pt-br`) já existia
- [x] 3.2 Overrides por página em `site.seo.pages` (título, descrição, imagem, `noindex`) com validação de limites
- [x] 3.3 `noindex` com meta robots e fora do `sitemap.xml`
- [x] 3.4 API e CLI de SEO por página (`seo-set` estendido)

## 4. Painel

- [x] 4.1 Seção "Rastreamento" na tela do site: IDs, validação e aviso sobre consentimento
- [x] 4.2 "SEO" por página no editor: campos, contadores, aviso de títulos duplicados e pré-visualização Google/compartilhamento

## 5. Validação

- [x] 5.1 Testes do motor: snippets, validação, ausência sem ID, títulos únicos, overrides, `noindex` e sitemap
- [x] 5.2 Teste de navegador: nenhum pedido ao GTM/Pixel antes do aceite, carga depois do aceite, recusa
- [x] 5.3 Testes do edge: dono, valores inválidos, flag desligada
- [x] 5.4 Documentado em `ops/DEPLOY.md`. A lista pública de subprocessadores é da plataforma; GTM e Pixel são contratados pelo dono do site e ficam no aviso de cookies

## Observações da implementação

- O `noscript` do GTM não é gerado: ele carregaria o contêiner sem consentimento.
- `POST /api/sites/{domínio}/tracking`, `GET /api/sites/{domínio}/seo/pages` e o campo `pages` do `PUT .../seo` são as APIs novas; salvar só `pages` (ou só as configurações do site) não apaga a outra metade.
- Corrigido no painel um `ReferenceError` ao abrir um site pela lista (`openSite`), que impedia o carregamento do estado de galeria, relatório e compartilhamento.
