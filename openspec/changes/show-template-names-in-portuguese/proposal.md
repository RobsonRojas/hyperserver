## Why

Na tela de criação de site, os cartões de template mostram os identificadores técnicos em inglês: `landing-page`, `real-estate` e `salon`. O painel é todo em português, e a descrição de cada cartão também. O pedido é que o nome dos templates apareça em português.

O campo `name` do catálogo (`ai-landing-engine/templates/catalog.json`) é um identificador: o painel o envia em `POST /api/sites` (`template: "salon"`), o disco usa a pasta `templates/<name>/`, os testes e o importador de sites o referenciam, e a spec `site-templates` exige que seja kebab-case único. Renomeá-lo quebraria a API e sites existentes. Falta um nome de exibição separado, e o painel mostra `tpl.name` em três lugares: o cartão de criação, a lista de sites (`{{ site.template }} · {{ site.domain }}`) e o seletor do fluxo de importação.

## What Changes

- Cada template do catálogo ganha um campo `title` com o nome em português: "Página de apresentação" (`landing-page`), "Imobiliária" (`real-estate`) e "Salão de beleza" (`salon`).
- `GET /api/templates` passa a devolver o `title` junto de `name` e `description`; o `name` continua sendo o identificador e não muda.
- O painel exibe `title` (e cai para `name` se faltar) nos cartões de criação de site, no seletor de template da importação e na lista de sites.
- O CLI `site_render.py list` também mostra o `title`.
- Sem **BREAKING**: identificadores, pastas, API de criação e sites existentes não mudam; o novo campo é aditivo.

## Capabilities

### New Capabilities

Nenhuma.

### Modified Capabilities

- `site-templates`: o catálogo passa a expor um título de exibição em português por template, além do identificador.

## Impact

- `ai-landing-engine/templates/catalog.json` e os `template.json` de cada template (campo `title`).
- `admin-panel/index.html`: os três pontos que mostram o nome do template.
- `ai-landing-engine/site_render.py`: saída do `list`, e `get_template_meta` se o título precisar vir também do `template.json`.
- Sem mudança em `edge-host/src/routes.h`: `handle_templates` repassa o catálogo como está.
- `ai-landing-engine/tests/test_site_templates.py` e `tests/` da API: verificam o novo campo.
