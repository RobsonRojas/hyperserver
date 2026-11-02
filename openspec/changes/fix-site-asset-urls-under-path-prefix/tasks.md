## 1. URLs relativas no renderizador

- [x] 1.1 Em `ai-landing-engine/site_render.py`, criar o helper que calcula o prefixo relativo pela profundidade da página e normaliza apenas caminhos internos de raiz (ignora `http(s)://`, `//`, `#`, `mailto:`, `tel:`, `data:`)
- [x] 1.2 Fazer `page()` aceitar a profundidade e usar o helper para `style.css`, `app.js` e os links do menu
- [x] 1.3 Atualizar `templates/real-estate/render.py` (card, link de volta, imagens) para usar o helper
- [x] 1.4 Atualizar `templates/landing-page/render.py` e `templates/salon/render.py` se tiverem URLs de raiz
- [x] 1.5 Testes do engine: HTML da home e de `imovel/<id>` sem `href="/` ou `src="/` internos, e links externos e âncoras intactos

## 2. Imagens de exemplo

- [x] 2.1 Adicionar três SVGs de exemplo em `templates/real-estate/img/` e apontar `data.json` para eles
- [x] 2.2 Fazer o renderizador copiar os ativos estáticos do template (`style.css`, `app.js`, `img/*`) para o site gerado
- [x] 2.3 Teste: site criado do template tem os arquivos de imagem referenciados

## 3. Tipo de conteúdo no edge

- [x] 3.1 Em `edge-host/src/main.cpp`, servir arquivo sem extensão de página gerada (`imovel/<id>`) como `text/html; charset=utf-8`, restrito ao conteúdo de site
- [x] 3.2 Garantir que outros arquivos sem extensão mantêm o tipo atual
- [x] 3.3 Teste de smoke em `tests/` para `/site/<domínio>/imovel/<id>` com `Content-Type: text/html`

## 4. Sites existentes

- [x] 4.1 Adicionar ao CLI de `site_render.py` o comando de re-render em lote de `output/*` com `only_changed`
- [x] 4.2 Documentar o comando e o passo de migração em `ops/DEPLOY.md`

## 5. Validação e release

- [x] 5.1 Rodar a suíte do engine em Python 3.12 e 3.14 e `tests/browser/run.sh` com um site `real-estate` conferindo que o CSS é aplicado em `/site/<domínio>/` e na pré-visualização
- [ ] 5.2 Fazer o deploy, rodar o re-render em lote e conferir `https://usuario.ideiasemacao.com.br/site/imob-u1/index.html` no navegador
