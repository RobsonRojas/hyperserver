## Why

Em produção, abrir "Editar conteúdo" num site enviado por upload (`customization_mode: "uploaded-static"`, `template: "custom"`) mostra a faixa vermelha "content is not available" e a tela fica em "Carregando…". O painel chama `GET /api/sites/<domínio>/content`, que responde **500**. Reproduzido com o site `desmultado-teste-u2`; o `samarqand-u1`, também de upload, falha do mesmo jeito.

A causa: o editor de conteúdo lê os dados estruturados que o renderizador embute na página de um site de template (`site_render.extract_data`). Um site enviado por upload é HTML solto, sem esses dados, então `content_api.py read` levanta `ValueError: embedded site data not found in page`, o `except Exception` genérico devolve `{"error": "erro interno"}` com código 1 e o edge traduz isso em 500. Não é falha do servidor, e sim uma ação que não se aplica a esse tipo de site. Mesmo assim o painel oferece o link "Editar conteúdo" para todo site, e o usuário só descobre o problema ao clicar.

Esses sites têm outro caminho de edição (a IA, `uploaded-static-ai-editing`), mas nada na tela de lista o indica.

## What Changes

- `GET` e `PUT /api/sites/<domínio>/content` passam a responder **409** com a mensagem fixa "este site foi enviado por upload e não tem conteúdo estruturado; edite pelos arquivos ou pela IA" quando o site é de upload ou quando a página não traz dados embutidos. Nenhum erro 500 por causa de um tipo de site.
- O engine distingue "site sem dados embutidos" de falha interna: `content_api.py` devolve um erro próprio (código de saída e mensagem dedicados), em vez de `erro interno`.
- O painel deixa de mostrar "Editar conteúdo" nos sites de upload e mostra "Editar com IA", que abre a tela do site onde está o agente. Se alguém chegar à rota `#/editor/<domínio>` de um site desses, vê uma explicação e o link para a edição por IA, não uma faixa de erro.
- Sem **BREAKING** para sites de template: o comportamento deles não muda.

## Capabilities

### New Capabilities

Nenhuma.

### Modified Capabilities

- `site-content-editor`: o editor estruturado passa a declarar que só se aplica a sites com dados embutidos, e a recusar os demais de forma explícita (409) e sem erro de servidor.

## Impact

- `ai-landing-engine/content_api.py` (erro dedicado para página sem dados embutidos) e `ai-landing-engine/site_render.py` (exceção própria em vez de `ValueError` genérico).
- `edge-host/src/routes.h`: `handle_content_get` e `handle_content_put` mapeiam o código do engine para 409 e checam `customization_mode`.
- `admin-panel/index.html` e o CSS compilado (`admin-panel/vendor/*.css`, se surgirem classes novas): link condicional na lista e mensagem na rota do editor.
- Testes: engine (leitura de página sem dados), edge/E2E (409 em site de upload, 200 em template) e painel (Chrome driver: lista e rota do editor).
- Ao fim, o site de teste `desmultado-teste-u2` em produção deve poder ser aberto sem erro.
