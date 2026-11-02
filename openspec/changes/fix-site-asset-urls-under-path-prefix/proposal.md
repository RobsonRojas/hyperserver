## Why

Em `https://usuario.ideiasemacao.com.br/site/imob-u1/index.html` e na pré-visualização do painel, o site do template `real-estate` aparece sem estilo. O HTML gerado referencia tudo por caminho absoluto de raiz (`/style.css`, `/app.js`, `/imovel/<id>`, `/index.html`, `/img/...`), o que só funciona quando o site é servido na raiz do host (domínio próprio ou subdomínio da plataforma). Pelo painel o site é servido sob um prefixo, `/site/<domínio>/` (iframe e "abrir em nova aba") e `/site-preview/<token>/` (pré-visualização), então o navegador pede `/style.css` na raiz do host e recebe 404. Confirmado em produção: `/site/imob-u1/style.css` responde 200 `text/css`, mas `/style.css` responde 404. O problema não é do template: a casca de página compartilhada (`site_render.page`) tem o mesmo defeito em `landing-page` e `salon`.

Dois defeitos relacionados apareceram na mesma investigação: as páginas de detalhe (`imovel/<id>`, sem extensão) saem como `application/octet-stream`, então o navegador baixa o arquivo em vez de exibir; e as imagens de exemplo (`/img/ap-001.jpg`) nunca são geradas, então dão 404 em qualquer modo.

## What Changes

- O renderizador passa a gerar referências internas relativas à página (`style.css`, `app.js`, `imovel/<id>`, `../index.html`, `../style.css` nas páginas de detalhe), calculadas pela profundidade de cada página, para funcionar em qualquer ponto de montagem: raiz do host, `/site/<domínio>/` e `/site-preview/<token>/`.
- Links de menu e de catálogo gerados pelo renderizador seguem a mesma regra; URLs externas, âncoras (`#contato`) e esquemas (`mailto:`, `tel:`) ficam intactos.
- O edge serve arquivos sem extensão que são páginas geradas (`imovel/<id>`) como `text/html`, em vez de `application/octet-stream`.
- O template `real-estate` passa a incluir imagens de exemplo que realmente existem no site gerado, ou o renderizador deixa de emitir `<img>` para arquivo inexistente.
- Sites já publicados precisam ser regerados; entra um comando de re-render em lote para os sites existentes.
- Sem **BREAKING**: o conteúdo e o layout visíveis não mudam, só o modo de referenciar os arquivos.

## Capabilities

### New Capabilities

Nenhuma.

### Modified Capabilities

- `site-rendering`: páginas geradas passam a funcionar em qualquer ponto de montagem, páginas sem extensão são entregues como HTML, e os recursos que a página referencia passam a existir.

## Impact

- `ai-landing-engine/site_render.py` (casca `page()`, menu, cálculo do prefixo relativo) e `ai-landing-engine/templates/*/render.py` (links e imagens).
- `ai-landing-engine/templates/real-estate/` (imagens de exemplo e `data.json`).
- `edge-host/src/main.cpp`: tipo de conteúdo de caminhos sem extensão sob a superfície de sites.
- `ai-landing-engine/tests/`: testes de URLs relativas e de página sem extensão; `tests/` do edge para o tipo de conteúdo.
- Sites já gerados em `shared/output/` (regeração) e `ops/DEPLOY.md`.
