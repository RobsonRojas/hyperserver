## Context

Veja `proposal.md` (Why). A casca `site_render.page()` e os `render.py` dos templates escrevem URLs com `/` inicial. O edge serve sites de três formas: pela raiz do host (domínio próprio ou subdomínio da plataforma), em `/site/<domínio>/<resto>` e em `/site-preview/<token>/<resto>`. Os dois últimos existem para o iframe do painel. O mesmo HTML estático é usado nos três, então ele não pode assumir o prefixo. Páginas de detalhe são gravadas sem extensão (`imovel/<id>`) e `content_type_for` do edge só conhece extensões.

## Goals / Non-Goals

**Goals:**
- O mesmo HTML gerado funciona na raiz, em `/site/<domínio>/` e na pré-visualização.
- Páginas sem extensão abrem no navegador.
- Imagens de exemplo existem.
- Sites existentes são corrigidos por re-render.

**Non-Goals:**
- Mudar o roteamento de hosts ou o formato de URL público dos sites.
- Mudar layout, CSS ou conteúdo dos templates.
- Corrigir o canonical `https://imob-u1/` (domínio de teste sem TLD): é do módulo de SEO e só aparece em nomes sem ponto; fica como observação.

## Decisions

- **URLs relativas à página, com prefixo calculado pela profundidade** (`""` para `index.html`, `"../"` para `imovel/<id>`). Alternativa: injetar `<base href>` no edge ou no HTML. Descartada porque `<base>` não afeta caminhos que começam com `/`, quebraria âncoras (`#catalogo` passaria a apontar para o `<base>`) e dependeria do ponto de montagem no momento da geração. Alternativa: o edge reescrever o HTML por requisição. Descartada: contradiz "servido estático, sem lógica por requisição" (spec `site-rendering`) e custa CPU.
- **Uma única passada em `render_site`** (`relativize_html`), que reescreve só valores de atributo `href="/..."` e `src="/..."` que começam com uma única `/`, pela profundidade da página. Ignora `http(s)://`, `//`, `#`, `mailto:`, `tel:` e `data:`. Roda depois que o template renderiza e antes da etapa do formulário de contato (que posta em `/forms/<domínio>`, rota de raiz da plataforma) e do SEO. Alternativa inicial: um helper chamado por `page()` e por cada `render.py`. Trocada porque a passada única cobre todos os templates (inclusive os que vierem) sem exigir que cada um lembre de usar o helper, e é segura: o texto das páginas é escapado pelos renderizadores, então um `href="/..."` entre aspas só pode ser atributo gerado pelo template. Os dados embutidos (`window.SITE_DATA`) ficam intactos, porque o JSON não está em atributo.
- **Tipo de conteúdo para caminho sem extensão:** no edge, sob `/site/`, `/site-preview/` e no host de site, um arquivo sem extensão dentro de `output/<domínio>/` é servido como `text/html`. Alternativa: gerar as páginas como `imovel/<id>.html`. Descartada: muda as URLs públicas já indexadas e o sitemap.
- **Imagens de exemplo:** o template `real-estate` passa a trazer três SVGs leves em `img/` e o renderizador os copia junto de `style.css` e `app.js` (lista de ativos estáticos por template). SVG evita binário no repositório. Alternativa: remover `image` do `data.json`. Descartada: o card e o detalhe do imóvel perdem a área visual.
- **Re-render em lote:** comando no CLI do `site_render` que percorre `output/*` e regera cada site a partir dos dados embutidos, usando `rerender(only_changed=True)`.

## Risks / Trade-offs

- [Conteúdo do usuário com links de raiz, como `/contato`, seria reescrito ou ficaria quebrado] → o helper só trata links gerados pelo renderizador; links dentro de texto livre ficam como estão.
- [Páginas já indexadas têm o mesmo caminho, mas HTML diferente] → o caminho público não muda, só o conteúdo; o sitemap e o canonical continuam iguais.
- [Re-render em lote reescreve muitos sites de uma vez] → usar `only_changed=True`, rodar sob lock por site e começar pelo site de teste `imob-u1`.
- [Tipo de conteúdo `text/html` para qualquer extensionless pode expor arquivo estranho como HTML] → restringir a arquivos que o gerador criou (lista de páginas do site) ou a diretórios `imovel/`, não a qualquer caminho.

## Migration Plan

1. Implementar, testar em Python 3.12 e 3.14 e no navegador headless (`tests/browser/run.sh`) com o site `real-estate`.
2. Publicar a release e fazer o deploy.
3. Rodar o re-render em lote nos sites existentes, começando por `imob-u1`, e conferir a página publicada e a pré-visualização.
4. Rollback: `ops/rollback.sh` volta o edge e o engine; os sites já regerados continuam válidos, porque URLs relativas também funcionam na raiz.
