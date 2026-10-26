## Context

A produção roda `edge_host` como serviço systemd, com Caddy na frente (ver `ops/TLS.md`). Hoje o `deploy.sh` compila na máquina do operador e troca uma pasta em `TARGET_DIR`, mas o estado (banco `hosting_admin.sqlite`, saída dos sites em `ai-landing-engine/output`, locks e prévias do editor) fica dentro da árvore da aplicação. Uma troca de pasta simples apagaria sites e usuários. O edge resolve engine, migrações e painel pelo caminho do executável (`exe_dir()/../ai-landing-engine`, etc.) e o banco pelo diretório de trabalho (`hosting_admin.sqlite` relativo). Já existe `release.yml`, que empacota por tag, e a CI (`ci.yml`) roda testes em cada push.

## Goals / Non-Goals

**Goals:**
- Cada commit aprovado na `main` chega ao servidor sem intervenção manual.
- Nenhuma versão ativa sem `/healthz` verde; rollback automático e manual.
- Estado de produção (banco, sites gerados, configuração) preservado entre releases.
- Nenhum segredo no GitHub nem no repositório.

**Non-Goals:**
- Deploy de múltiplos servidores ou blue/green com balanceador (a produção é uma máquina).
- Migrações com downgrade; a regra é compatibilidade para trás (ver D6).
- Substituir o webhook assinado de deploy de sites de tenants (`/deploy`); é outro fluxo.

## Decisions

### D1 — Gatilho: `workflow_run` após a CI verde
`deploy.yml` roda em `workflow_run` do workflow `ci` quando `conclusion == success` e `head_branch == main`. Assim o deploy nunca começa antes de os testes passarem, e nenhum commit não testado vai para o servidor.
- *Alternativa descartada:* repetir os testes dentro do deploy — duplica a CI e atrasa o rollback.

### D2 — Transporte: runner self-hosted no servidor, sem SSH de fora
Um runner do GitHub Actions instalado no servidor, com label `superserver-prod`, abre conexão de saída para o GitHub e executa o job localmente. Nenhuma porta de entrada e nenhuma chave SSH ficam no GitHub.
- *Alternativa descartada:* SSH a partir do GitHub com chave de deploy — exige porta 22 aberta ao mundo e uma chave privada guardada como segredo do repositório.
- *Risco aceito:* quem controla um job do repositório controla o servidor. Mitigações: o runner só aceita jobs deste repositório; o workflow só roda a partir da `main`; o usuário de deploy tem permissão apenas sobre `/opt/superserver` e sobre `systemctl restart superserver-edge` (regra em `sudoers`).
- Se o repositório for público, runners self-hosted não devem ser usados sem restrição de fork; a decisão depende da visibilidade do repositório e fica como pergunta em aberto.

### D3 — Layout de releases com estado compartilhado
```
/opt/superserver/
  releases/<sha>/            edge-host/edge_host, ai-landing-engine/ (sem output), admin-panel/, edge-host/migrations/, edge-host/seeds/
  shared/                    hosting_admin.sqlite, output/ (sites gerados, .locks, .previews), logs/
  current -> releases/<sha>  link ativo
```
- A release aponta `ai-landing-engine/output` para `shared/output` (symlink criado pelo deploy), então sites, locks e prévias sobrevivem às trocas.
- O serviço usa `WorkingDirectory=/opt/superserver/shared`, de modo que `hosting_admin.sqlite` fica em `shared/`. O binário é chamado por `/opt/superserver/current/edge-host/edge_host`, e assim engine, migrações e painel vêm da release ativa.
- Mantêm-se as últimas 5 releases; as antigas são removidas, exceto a ativa e a anterior.
- Migração única: mover o banco atual de `edge-host/hosting_admin.sqlite` (se existir) para `shared/` antes do primeiro deploy automático. Está documentado no runbook; o deploy não move arquivos de dados sozinho.

### D4 — Ordem do deploy
1. Checkout do SHA, build em Release no próprio runner (`cmake` + `make`).
2. Montar `releases/<sha>/` com binário, engine, painel, migrações e seeds; criar os symlinks de estado.
3. **Candidato:** subir o binário novo com o mesmo ambiente, em porta alternativa (`EDGE_PORT` = porta atual + 1), e exigir `/healthz` = `ok` em até 30 s. Isso roda as migrações contra o banco compartilhado antes de tocar no serviço vivo.
4. Se o candidato falhar: derrubar o candidato, apagar a release nova, sair com erro. O serviço vivo não foi tocado.
5. **Troca:** registrar a release ativa atual, parar o serviço, trocar `current` para o SHA novo, iniciar o serviço e exigir `/healthz` em até 30 s.
6. Se a troca falhar: reverter `current` para a release anterior, iniciar o serviço, exigir `/healthz`, e marcar o deploy como falho.
- A janela de indisponibilidade é o intervalo entre parar e iniciar o serviço (poucos segundos).

### D5 — Concorrência
`concurrency: { group: production-deploy, cancel-in-progress: false }`. O GitHub mantém um deploy em execução e no máximo um pendente; um novo pendente substitui o anterior. Isso atende ao requisito de não interromper um deploy em andamento.

### D6 — Migrações compatíveis para trás
Como o rollback volta o binário antigo a um banco que pode já ter migrações novas, toda migração deve ser aditiva (novas colunas com default, novas tabelas), e o binário anterior precisa ignorá-las. Migrações destrutivas exigem dois deploys (primeiro deixar de usar, depois remover). Isso é verificado em revisão, não por código.

### D7 — Segredos
`/etc/superserver/edge.env` é lido pelo serviço via `EnvironmentFile` e nunca é tocado pelo deploy. O workflow não tem segredos próprios além do token efêmero do runner. A checagem `ops/SECRETS.md` segue valendo.

## Risks / Trade-offs

- [Runner comprometido dá acesso ao servidor] → restrição de jobs ao repositório e à `main`; usuário sem root; `sudoers` mínimo; revisão obrigatória em PRs para `main`.
- [Migração incompatível quebra o rollback] → regra D6 e teste de rollback com o banco já migrado.
- [Candidato passa e o serviço vivo falha no boot] → rollback automático (passo 6) cobre; a janela é curta.
- [Disco cheio por releases] → retenção de 5 releases.
- [Build demorado no runner] → cache do CMake por SHA não é usado; aceito, a build do edge é curta.

## Migration Plan

1. Preparar o servidor: usuário `deploy`, diretórios de `/opt/superserver`, mover o banco para `shared/`, unidade systemd apontando para `current`, `sudoers`.
2. Instalar o runner com label `superserver-prod` e rodar o deploy manualmente uma vez.
3. Ativar `deploy.yml` com o `workflow_run`. Primeiro deploy observado em staging (ver tarefas).
4. Remover o `deploy.sh` antigo do fluxo de produção (mantido só para uso local documentado).
- **Rollback do próprio mecanismo:** desabilitar o workflow `deploy.yml`; o serviço continua na release ativa.

## Decisions Taken

- Transporte: runner self-hosted no servidor (D2), decidido pelo responsável.
- Repositório privado: o risco de fork do runner self-hosted não se aplica; a restrição de jobs ao próprio repositório continua.

## Open Questions

- Primeiro deploy: sem servidor de staging, o primeiro teste roda em produção numa janela combinada, com rollback já preparado. Confirmar a janela.
