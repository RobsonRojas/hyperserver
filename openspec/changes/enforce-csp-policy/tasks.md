## 1. Reporting

- [x] 1.1 Endpoint `POST /api/csp-report` com contagem por diretiva e origem, limite de taxa, tabela limitada e sem dados pessoais; `report-uri` em toda política
- [x] 1.2 Visão de administrador (`GET /api/admin/csp-reports` e tela "Revisões e segurança")

## 2. Sites

- [ ] 2.1 Remover scripts e estilos em linha da saída do motor (o bloco de dados `window.SITE_DATA` e o estilo da cor do cabeçalho ainda são em linha, e o editor lê os dados desse bloco)
- [ ] 2.2 Testes de que as páginas não têm código em linha

## 3. Rollout

- [x] 3.1 Critério e roteiro em `ops/PRODUCTION_PENDING.md` e `ops/DEPLOY.md`
- [ ] 3.2 Ativar a aplicação da política (`CSP_ENFORCE=true`) depois de 7 dias sem violações novas: ação operacional em produção
