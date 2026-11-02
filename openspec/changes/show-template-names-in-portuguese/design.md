## Context

Veja `proposal.md` (Why). O catálogo `templates/catalog.json` é servido por `GET /api/templates` sem transformação (`handle_templates` lê o arquivo e devolve `templates`), e o painel guarda a lista em `templates` e mostra `tpl.name` em dois lugares (cartão e seletor de importação), mais `site.template` na lista de sites. O identificador também aparece em `POST /api/sites`, `site_import.py`, nos testes e na pasta de cada template.

## Goals / Non-Goals

**Goals:**
- Nomes em português nas telas que mostram o template.
- Nenhuma mudança de identificador, API de criação ou dado de site.

**Non-Goals:**
- Traduzir o conteúdo dos templates (textos de exemplo já são em português) ou as descrições (já estão).
- Internacionalização com troca de idioma: só português, que é o idioma do produto.
- Renomear pastas ou chaves de template.

## Decisions

- **Campo novo `title` no catálogo**, ao lado de `name` e `description`. Alternativa: renomear `name`. Descartada: é a chave de criação, de pasta e de importação, e a spec exige kebab-case. Alternativa: tabela de tradução no painel (`{'salon': 'Salão'}`). Descartada: duplica dado que pertence ao catálogo, e um template novo ficaria sem nome até alguém editar o painel.
- **`title` também em cada `template.json`**, espelhando o catálogo, porque `get_template_meta` lê o `template.json` do site gerado e o editor pode precisar do nome. O catálogo é a fonte para a lista; o `template.json` mantém os dois arquivos coerentes. Um teste confere que os dois concordam.
- **Painel com `tpl.title || tpl.name`.** Mantém funcionando um catálogo antigo ou um template novo sem título, em vez de mostrar vazio. Na lista de sites, que hoje mostra `site.template` (o identificador), o painel procura o título na lista de templates já carregada e usa o identificador se não achar.
- **Nomes escolhidos:** "Página de apresentação" para `landing-page`, "Imobiliária" para `real-estate`, "Salão de beleza" para `salon`. "Landing page" é comum em português, mas o pedido é um nome em português; a descrição já usa "Landing page" no texto. Os nomes ficam num só lugar e se ajustam com uma linha.
- **Sem mudança no edge.** `handle_templates` repassa os objetos do catálogo; um campo extra chega ao painel sozinho.

## Risks / Trade-offs

- [Um cliente de API que lista templates recebe um campo a mais] → mudança aditiva; clientes que ignoram campos desconhecidos não são afetados.
- [Título e identificador divergem em `catalog.json` e `template.json`] → teste de coerência entre os dois arquivos.
- [Lista de sites carregada antes da lista de templates] → mostrar o identificador até a lista chegar, e atualizar sem recarregar a página.
- [A tradução "Página de apresentação" pode não agradar] → é um valor de dado, não de código; trocar exige só editar o JSON.

## Migration Plan

1. Adicionar `title` aos JSON, ajustar o painel e o `list` do CLI, e rodar os testes do engine e do navegador.
2. Publicar e fazer o deploy com `ops/setup-and-deploy.sh deploy`; não há migração de dados, nem re-render.
3. Validar no navegador em "Criar site" e na lista de sites.
4. Rollback: `ops/rollback.sh`; o campo extra no JSON é inofensivo para a versão anterior.
