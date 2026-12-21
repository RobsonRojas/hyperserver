## Context

`handle_content_get` roda `content_api.py read <site_dir>` e traduz qualquer saída que não seja JSON com código 0 em `500 "content is not available"`. `content_api.py main` captura `Exception` e imprime `{"error": "erro interno"}` por desenho, para não vazar detalhes. Um site de upload não tem o bloco de dados embutido, então `site_render.extract_data` levanta `ValueError("embedded site data not found in page")`, que cai nesse `except` genérico. O edge já sabe o tipo do site: `customization_mode(site)` devolve `uploaded-static` quando `template_name == "custom"`, e `site_json` o expõe na lista.

## Goals / Non-Goals

**Goals:** nenhum 500 por causa do tipo de site; o painel não oferece uma ação que não funciona; sites de template ficam idênticos.

**Non-Goals:** criar um editor estruturado para sites de upload; reescrever o HTML enviado; mudar a edição por IA.

## Decisions

1. **Duas camadas de proteção, não uma.** O edge checa `customization_mode` antes de chamar o engine (barato, sem subprocesso) e responde 409. O engine, além disso, levanta uma exceção própria `NoEmbeddedData` e `content_api.py` a mapeia para um código de saída dedicado (3) e `{"error": "no-structured-content"}`. Assim, um site de template cuja página perdeu o bloco de dados (por edição manual ou da IA) também recebe 409 e não 500. Alternativa descartada: só checar `customization_mode` no edge, que deixaria o 500 para o segundo caso.
2. **409 e não 404 ou 422.** O recurso existe e o pedido é válido; o conflito é com o estado do site. A mensagem é fixa, sem caminhos nem detalhes.
3. **Painel por `customization_mode`.** A lista já recebe o campo; basta `v-if`. A rota `#/editor/<domínio>` trata 409 com uma explicação em vez da faixa de erro, porque o usuário pode chegar por um favorito ou link antigo.
4. **Erro genérico preservado.** Qualquer outra exceção continua em `erro interno` → 500; o teste cobre que o detalhe não vaza.

## Risks / Trade-offs

- Um site de template que perca o bloco de dados deixa de dar 500 e passa a dar 409 com uma mensagem que fala em "upload". Mitigação: a mensagem diz "não tem conteúdo estruturado" sem afirmar a causa.
- Se `customization_mode` ganhar novos valores, a lista deve decidir pelo valor "template" e não por exclusão de "uploaded-static". Fica registrado nas tarefas.

## Migration Plan

Sem migração de dados. Entra pelo deploy automático; reversível por rollback de release.
