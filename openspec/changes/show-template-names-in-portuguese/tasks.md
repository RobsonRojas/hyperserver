## 1. Catálogo

- [x] 1.1 Adicionar `title` em português a cada entrada de `ai-landing-engine/templates/catalog.json`: "Página de apresentação", "Imobiliária", "Salão de beleza"
- [x] 1.2 Espelhar o mesmo `title` em `templates/landing-page/template.json`, `templates/real-estate/template.json` e `templates/salon/template.json`
- [x] 1.3 Em `ai-landing-engine/site_render.py`, mostrar o `title` na saída de `list` mantendo o `name`

## 2. Painel

- [x] 2.1 Em `admin-panel/index.html`, mostrar `tpl.title || tpl.name` no título do cartão de criação de site
- [x] 2.2 Mostrar `tpl.title || tpl.name` nas opções do seletor de template da importação, mantendo `name` como valor
- [x] 2.3 Na lista de sites, trocar `site.template` pelo título buscado na lista de templates carregada, com o identificador como fallback

## 3. Testes

- [x] 3.1 Em `ai-landing-engine/tests/test_site_templates.py`, verificar que cada template do catálogo tem `title` não vazio e que `catalog.json` e `template.json` concordam
- [x] 3.2 Em `tests/`, verificar que `GET /api/templates` devolve `name`, `title` e `description`, e que `POST /api/sites` com `template: "salon"` continua funcionando
- [x] 3.3 Rodar `python3 -m unittest discover -s ai-landing-engine/tests`, `python3 -m unittest discover -s tests` e `tests/browser/run.sh`

## 4. Release

- [ ] 4.1 Fazer o deploy e validar no navegador em `https://usuario.ideiasemacao.com.br`: tela de criação, importação e lista de sites
