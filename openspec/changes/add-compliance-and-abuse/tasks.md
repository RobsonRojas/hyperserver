# Tasks: add-compliance-and-abuse

## 1. Canal de denúncia e triagem

- [ ] 1.1 Migrações: `abuse_cases`, `moderation_events`, `site_suspensions`, `path_blocks`, `dpa_acceptances`, `incidents`, `admin_audit`
- [ ] 1.2 Implementar página e endpoint público `POST /abuse/report` com categorias, alvo, descrição, contato opcional e rate limit
- [ ] 1.3 Gerar identificador de caso e confirmação ao denunciante; registrar encaminhamento por e-mail
- [ ] 1.4 Implementar fila de triagem com estados, prioridade, prazos (24 h/72 h), responsável e notas
- [x] 1.5 Adicionar papéis `moderator`/`admin` e restringir a fila a eles

## 2. Ações de moderação

- [ ] 2.1 Implementar aviso, suspensão de site/domínio, bloqueio de path e dispensa com motivo, ator e timestamp
- [ ] 2.2 Integrar suspensão ao roteamento do edge com cache de status e resposta `410` neutra
- [ ] 2.3 Implementar notificação ao dono (motivo + apelação) e confirmação ao denunciante
- [x] 2.4 Implementar apelação com revisor obrigatoriamente diferente do autor da ação e reversão registrada
- [ ] 2.5 Implementar auditoria append-only com encadeamento de hash e consulta somente leitura no painel
- [ ] 2.6 Testes: denúncia sem conta, caso prioritário, suspensão neutraliza conteúdo, outro site segue no ar, revisor independente e reversão

## 3. Governança de privacidade

- [x] 3.1 Criar `ops/privacy/ropa.yaml` versionado com finalidades, categorias, base legal, retenção e destinatários
- [ ] 3.2 Criar `ops/privacy/subprocessors.yaml` (LLM, e-mail, pagamentos, hospedagem) e renderizar a lista no painel
- [ ] 3.3 Implementar aceite de DPA por tenant com versão, timestamp e usuário, e aviso prévio de mudança
- [ ] 3.4 Implementar registro de incidentes (severidade, escopo, linha do tempo, ações) e runbook `ops/privacy/INCIDENT.md`
- [ ] 3.5 Implementar trilha de auditoria de acesso administrativo e consulta pelo operador
- [ ] 3.6 Garantir que a política pública reflita finalidades e bases documentadas

## 4. Retenção e expurgo

- [ ] 4.1 Implementar job de retenção por categoria com prazos configuráveis e respeito a legal hold
- [ ] 4.2 Implementar modo relatório (contagens sem apagar) antes de habilitar exclusão
- [ ] 4.3 Testes: expurgo por categoria, legal hold bloqueia exclusão, evidência expira e auditoria é preservada pelo prazo

## 5. Interface e validação

- [ ] 5.1 Adicionar telas administrativas de triagem, histórico do caso, suspensões e incidentes
- [ ] 5.2 Adicionar página pública de denúncia e link na política/rodapé
- [ ] 5.3 Documentar prazos, papéis, critérios de urgência e fluxo de apelação em `ops/privacy/ABUSE.md`
- [ ] 5.4 Testes E2E de denúncia→triagem→suspensão→apelação→restauração e de aceite de DPA
- [ ] 5.5 Rodar suíte completa e validar flags de rollback (`ABUSE_ENFORCEMENT`, retenção em modo relatório)


## Progresso da primeira rodada

- 1.1: migração 015 com abuse_cases, site_suspensions e admin_audit. Faltam moderation_events, path_blocks, dpa_acceptances e incidents.
- 1.2: endpoint POST /abuse/report (público, com limite por IP). Falta a página pública.
- 1.3: código do caso e prazo na resposta. Falta o encaminhamento por e-mail.
- 1.4: fila de triagem com prioridade e prazo (24 h urgente, 72 h normal). Faltam responsável, notas e transições de estado pela API.
- 2.1: suspensão de domínio com motivo, ator e data. Faltam o aviso prévio e a dispensa.
- 2.2: edge responde 410 neutro para domínio suspenso, nas duas rotas. Falta o cache de status.
- 2.5: auditoria com encadeamento de hash e verificação (GET /api/moderation/audit). Falta a tela no painel.
- 2.6: testes de denúncia anônima, fila restrita, suspensão, outro site no ar e auditoria adulterada (tests/test_abuse.py). Faltam os testes de apelação e de revisor independente.
- 2.4: apelação do dono, decisão por revisor independente e reversão registrada (restore). Testado em tests/test_abuse.py.
- 3.1 e 3.2: ops/privacy/ropa.yaml e ops/privacy/subprocessors.yaml (rascunhos a revisar pelo jurídico). Falta renderizar a lista no painel.
- 3.3: aceite de DPA com versão, data e usuário (POST /api/dpa/accept). Falta o aviso prévio de mudança.
- 3.4: registro de incidentes (POST /api/moderation/incidents) e runbook em ops/privacy/INCIDENT.md. Falta endpoint para linha do tempo e ações.
- 5.3: ops/privacy/ABUSE.md com fluxo, prazos e apelação.
