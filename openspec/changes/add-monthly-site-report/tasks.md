## 1. Dados e preferência

- [x] 1.1 Migração: `report_sends` (site, mês) e `site_report_optout` por site
- [x] 1.2 Agregação mensal de visualizações, visitantes, páginas mais vistas e contatos, com comparação ao mês anterior (a partir de `analytics_daily` e `leads`)

## 2. Envio

- [x] 2.1 E-mail em português e versão curta para sites sem atividade (no máximo a cada 3 meses)
- [x] 2.2 Execução idempotente em lotes (`SITE_REPORT_BATCH`), a cada 6 horas no processo mestre e sob demanda (`POST /api/admin/reports/run`); falha vira nova tentativa, até 5
- [x] 2.3 Link de descadastro assinado (`/api/reports/unsubscribe/<site>/<token>`) e página de confirmação
- [x] 2.4 Chave no painel (tela do site) e flag `SITE_REPORT_ENABLED`

## 3. Validação

- [x] 3.1 Testes com SMTP simulado: envio único, reexecução, opt-out, token inválido, site sem atividade, falha e nova tentativa (`tests/test_site_report.py`, 6) e chave no painel (navegador)
- [ ] 3.2 Envio de teste real (SMTP de produção) pelo administrador. Documentado em `ops/DEPLOY.md`
