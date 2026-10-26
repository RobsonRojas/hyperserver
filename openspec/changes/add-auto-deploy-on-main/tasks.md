## 1. Preparação do servidor

- [ ] 1.1 Criar o usuário `deploy` sem login interativo e a estrutura `/opt/superserver/{releases,shared/output,shared/logs}` com dono `deploy`
- [ ] 1.2 Mover o banco atual (`edge-host/hosting_admin.sqlite`, se existir) para `/opt/superserver/shared/` e registrar o caminho antes do primeiro deploy
- [ ] 1.3 Criar a unidade systemd `superserver-edge` com `WorkingDirectory=/opt/superserver/shared`, `EnvironmentFile=/etc/superserver/edge.env` e `ExecStart=/opt/superserver/current/edge-host/edge_host`
- [ ] 1.4 Criar a regra de `sudoers` que permite ao usuário `deploy` só `systemctl start|stop|restart|status superserver-edge`
- [ ] 1.5 Instalar o runner self-hosted do GitHub como usuário `deploy`, com label `superserver-prod`, e confirmar que ele só aceita jobs deste repositório

## 2. Script de deploy e rollback (ops/)

- [x] 2.1 Criar `ops/deploy-release.sh <sha>`: build em Release, montagem de `releases/<sha>/`, symlinks de estado (`output`) e retenção de 5 releases
- [x] 2.2 Implementar a etapa de candidato em porta `EDGE_PORT+1` com `/healthz` em até 30 s, e a remoção da release se falhar
- [x] 2.3 Implementar a troca: registrar a release ativa, parar o serviço, trocar `current`, iniciar e exigir `/healthz`
- [x] 2.4 Implementar o rollback automático para a release anterior quando a troca falhar, com registro do motivo
- [x] 2.5 Criar `ops/rollback.sh [sha]`: volta para a release anterior ou para a indicada, sem recompilar
- [x] 2.6 Garantir que o script nunca lê nem escreve `/etc/superserver/edge.env` nem o banco (checagem por teste)

## 3. Workflow do GitHub Actions

- [x] 3.1 Criar `.github/workflows/deploy.yml` com `workflow_run` do `ci`, filtrado por `conclusion == success` e `head_branch == main`
- [x] 3.2 Definir `runs-on: [self-hosted, superserver-prod]` e `concurrency: { group: production-deploy, cancel-in-progress: false }`
- [x] 3.3 Fazer checkout do `head_sha` do run do CI e chamar `ops/deploy-release.sh`
- [x] 3.4 Publicar no resumo do job o SHA implantado, a release anterior e o resultado do healthz

## 4. Testes

- [x] 4.1 Teste local do script com serviço simulado (unidade fake e porta de teste): deploy saudável troca `current` e mantém o estado
- [x] 4.2 Teste de candidato com falha: o serviço vivo não é tocado e a release nova é removida
- [x] 4.3 Teste de falha na troca: o rollback reativa a release anterior e o healthz volta a responder
- [x] 4.4 Teste de preservação de estado: sites gerados e `hosting_admin.sqlite` sobrevivem a dois deploys seguidos
- [x] 4.5 Teste de concorrência: dois deploys pendentes resultam em um deploy de cada vez, com o mais recente por último

## 5. Documentação

- [x] 5.1 Criar `ops/DEPLOY.md`: arquitetura, runbook do primeiro deploy, rollback manual e onde ficam os logs
- [x] 5.2 Atualizar `ops/PRODUCTION_PENDING.md` com os itens manuais do servidor (usuário, runner, sudoers, migração do banco)
- [x] 5.3 Atualizar `README.md` com a seção de deploy automático

## 6. Validação

- [ ] 6.1 Primeiro deploy manual via `workflow_dispatch` com o SHA atual da `main`, com janela combinada
- [ ] 6.2 Push de um commit de teste na `main`, confirmar deploy automático e healthz verde
- [ ] 6.3 Push de um commit que quebra o boot, confirmar rollback automático e healthz verde na versão anterior
