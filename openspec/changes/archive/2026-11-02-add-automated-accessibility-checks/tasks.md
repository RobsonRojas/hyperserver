## 1. Audit

- [x] 1.1 axe-core 4.10.2 fixo em `tests/browser/vendor/` (licença MPL-2.0 junto)
- [x] 1.2 `tests/browser/a11y_check.mjs` nas páginas dos templates, da plataforma e do painel, em 375 e 1280 px, mais o menu aberto

## 2. Fixes

- [x] 2.1 Corrigido no painel: contraste dos botões coloridos, `title` nos `iframe` e regiões roláveis focáveis e nomeadas; templates, selo, aviso de cookies e páginas públicas passaram sem alteração
- [x] 2.2 Lista de exceções (`a11y_exceptions.json`) vazia: nenhuma violação aceita

## 3. CI

- [x] 3.1 Entra em `tests/browser/run.sh`, que o job de navegador do CI já executa (bloqueante desde o início)
