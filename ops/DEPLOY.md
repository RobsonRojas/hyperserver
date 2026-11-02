# Deploy automático da `main`

Cada push ou merge na `main` que passa na CI é implantado no servidor de produção.
O job roda no runner self-hosted instalado no próprio servidor, então não há SSH de fora
e não há segredo de deploy no GitHub.

## Como funciona

1. A CI (`ci.yml`) roda em cada push. Se o run da `main` termina com sucesso, o workflow
   `deploy.yml` começa (gatilho `workflow_run`).
2. O job faz checkout do commit que passou na CI e chama `ops/deploy-release.sh <sha>`.
3. O script compila o edge-host em Release e monta `releases/<sha>/`.
4. **Candidato:** a nova versão sobe numa porta de teste (`HEALTH_PORT + 1`), com um
   ambiente mínimo e sem segredos. Ela roda as migrações no banco compartilhado e precisa
   responder `/healthz` com `ok`. O serviço vivo não é tocado nesta etapa.
5. **Troca:** o serviço para, `current` aponta para a release nova, e o serviço inicia.
   O `/healthz` precisa responder `ok` em até 30 s.
6. **Rollback automático:** se a troca falhar, `current` volta para a release anterior,
   o serviço reinicia nela e o deploy termina com código de saída 2.
7. A release anterior fica guardada. São mantidas as últimas 5 releases.

Um deploy por vez. Um push novo substitui o deploy que ainda espera; um deploy em
andamento não é interrompido.

## Layout no servidor

```
/opt/superserver/
  releases/<sha>/             binário, engine, painel, migrações, seeds
  releases/<sha>/ai-landing-engine/output -> ../../../shared/output
  shared/
    hosting_admin.sqlite      banco de produção (nunca copiado entre releases)
    output/                   sites gerados, locks e prévias do editor
    deploy.conf               HEALTH_PORT=<porta pública do serviço>
    state/previous            release anterior, usada pelo rollback
    logs/deploy.log           histórico de deploys e rollbacks
  current -> releases/<sha>   release ativa
```

O segredo e a configuração ficam em `/etc/superserver/edge.env`, lido pelo serviço
systemd via `EnvironmentFile`. O deploy nunca lê nem escreve esse arquivo.

## Ver o estado

```bash
readlink /opt/superserver/current               # release ativa
ls -1t /opt/superserver/releases                # releases disponíveis
tail -n 20 /opt/superserver/shared/logs/deploy.log
curl -s http://127.0.0.1:8080/healthz           # deve responder: ok
```

No GitHub, o resumo do job de deploy mostra o commit, o resultado e as linhas de log do
script.

## Rollback manual

```bash
sudo -u deploy /opt/superserver/ops/rollback.sh           # volta para a release anterior registrada
sudo -u deploy /opt/superserver/ops/rollback.sh <sha>     # volta para uma release específica
```

O rollback não recompila nada. Se a release escolhida não existir mais no servidor
(retenção), ele informa e não faz nada.

## Regras para mudanças de banco

O rollback volta o binário antigo para um banco que pode já ter migrações novas. Por isso:

- Migrações são aditivas: novas tabelas, novas colunas com valor padrão.
- Remover ou renomear coluna exige dois deploys: primeiro a versão que deixa de usar a
  coluna, depois a migração que a remove.

## Primeiro deploy (runbook)

Ver `ops/PRODUCTION_PENDING.md`, seção de deploy automático. Os passos 1 a 3 são feitos por
`ops/setup-and-deploy.sh setup` (veja a seção abaixo). Resumo:

1. Criar o usuário `deploy` e a estrutura de diretórios.
2. Mover `hosting_admin.sqlite` para `/opt/superserver/shared/`.
3. Instalar a unidade systemd `superserver-edge` (ver `ops/superserver-edge.service`).
4. Instalar o runner com a label `superserver-prod` como usuário `deploy`.
5. Rodar o deploy manualmente pelo `workflow_dispatch`, na janela combinada.
6. Fazer um push de teste e confirmar o deploy automático.

## Script de setup e deploy

`ops/setup-and-deploy.sh` provisiona o servidor e faz o deploy manual, sem o runner de CI.
Ele reaproveita `deploy-release.sh` (build, candidato, troca atômica, rollback automático).

```bash
ops/setup-and-deploy.sh setup    # provisiona o servidor (root/sudo, idempotente)
ops/setup-and-deploy.sh deploy   # build + release do commit atual
ops/setup-and-deploy.sh all      # setup e deploy (padrão)
ops/setup-and-deploy.sh verify   # confere setup e deploy (sai com 1 se algo falhar)
ops/setup-and-deploy.sh status   # release ativa, serviço e /healthz
```

**`verify`** só lê, nunca altera nada, e nunca imprime segredos. `deploy` e `all` o rodam no
fim (`VERIFY=0` desliga). Cada item é PASS, WARN (não reprova) ou FAIL (sai com código 1):

- **toolchain:** comandos, módulos Python e `libbrotli-dev`;
- **provisionamento:** usuário, diretórios, dono de `shared/`, `edge.env` com modo sem leitura
  pública, `ADMIN_PASSWORD` e `DEPLOY_SECRET` definidos, senha padrão e `EDGE_DEV_MODE=1`
  reprovados;
- **systemd:** unit instalada, habilitada e ativa, reinícios, timers de backup, sudoers válido;
- **release:** `current`, binário executável, migrações, seeds, painel, engine, `output`
  apontando para `shared/`, renderizador (`site_render.py list`, o `/healthz` não o exercita),
  bibliotecas do binário (`ldd`), `rollback.sh`, último log de deploy;
- **runtime:** `/healthz` = `ok`, `GET /` sem erro 5xx, porta não exposta em todas as
  interfaces, `integrity_check` do SQLite e erros recentes no journal.

**`setup`** (Ubuntu/Debian com systemd):

1. instala os pacotes de build e runtime;
2. cria o usuário `deploy`, `/opt/superserver/{releases,shared,ops}` e `shared/deploy.conf`;
3. cria `/etc/superserver/edge.env` (modo 640) com `ADMIN_PASSWORD` e `DEPLOY_SECRET`
   aleatórios, só se o arquivo não existir. Leia a senha com
   `sudo grep ADMIN_PASSWORD /etc/superserver/edge.env` e troque no primeiro login;
4. instala a unit `superserver-edge` e os timers de backup;
5. instala uma regra sudoers que permite ao `deploy` apenas `start`, `stop` e `restart`
   do serviço (validada com `visudo`);
6. com `MIGRATE_DB=/caminho/hosting_admin.sqlite`, copia um banco existente para `shared/`
   (o original é mantido).

Arquivos já existentes (`edge.env`, units, sudoers) nunca são sobrescritos: se diferirem,
o script avisa e deixa como está.

**`deploy`** resolve `DEPLOY_REF` (padrão `HEAD`) para um SHA, roda `deploy-release.sh` como
usuário `deploy` sobre uma exportação do commit (`git archive` para `shared/src/`, removida
no fim), então o repositório pode ficar em qualquer lugar, inclusive em `/root`. Depois copia
`ops/` para `/opt/superserver/ops`, onde o `rollback.sh` fica. Mudanças não commitadas não
entram na release; o script avisa se houver.

O rollback volta o binário e o engine da release anterior. Se a release anterior tiver um defeito
de engine (por exemplo, o módulo `compression.py` que encobre a biblioteca padrão do Python 3.14, antes
da release que o renomeou para `site_compression.py`), o rollback não corrige esse defeito.

Variáveis: `APP_ROOT`, `DEPLOY_USER`, `SERVICE`, `ENV_DIR`, `HEALTH_PORT`, `MIGRATE_DB`,
`DEPLOY_REF`, `SKIP_PACKAGES=1`, `SKIP_BACKUP_TIMERS=1`.

Não cobre Caddy/TLS (`ops/TLS.md`), o runner de CI nem o caminho Docker (`ops/CONTAINERS.md`).

## Falhas comuns

- **Candidato não responde:** veja `/opt/superserver/shared/logs/candidate.log`. A
  release é apagada e o serviço vivo continua na versão anterior.
- **Rollback falhou:** o serviço não responde nem na versão anterior. Veja
  `journalctl -u superserver-edge -n 100` e corrija manualmente antes de qualquer novo
  deploy.
- **Runner offline:** o job fica pendente. Verifique o serviço do runner no servidor.

## Regerar os sites existentes após mudar o renderizador

O deploy troca o binário e o engine, mas os sites já gerados ficam em `shared/output/` com o HTML
antigo. Depois de uma mudança no renderizador (por exemplo, as URLs relativas dos arquivos do site),
regere todos os sites, a partir do usuário `deploy`:

```bash
sudo -u deploy python3 /opt/superserver/current/ai-landing-engine/site_render.py \
    rerender-all --output /opt/superserver/shared/output
```

Cada site é regerado de forma atômica a partir dos dados guardados nele; um site com erro é
informado e fica como estava, e os demais seguem. A saída traz uma linha por site e, no fim,
"N regenerated, M failed" (código de saída 1 se algum falhou). Para um site só, use
`site_render.py rerender --site-dir /opt/superserver/shared/output/<domínio>`. Rode fora de edições
em andamento: o comando não usa o bloqueio de edição do painel.

## Roteamento por host (admin / usuário / sites)

Antes de ativar `HOST_ROUTING_ENFORCE=true`: DNS dos três nomes publicado, wildcard emitido (veja
`ops/TLS.md`) e avisos `host-routing:` do boot resolvidos. A webhook `/deploy` continua no host
`SUPERSERVER_HOST`, que não é bloqueado pela superfície. Rollback: `HOST_ROUTING_ENFORCE=false`.

A raiz dos hosts do painel (`https://admin.<base>/`, `https://usuario.<base>/`) abre o painel mesmo com
`HOST_ROUTING_ENFORCE=false`; só o nome desconhecido responde `404` (agora com um corpo curto).
Detalhes e tabela de hosts em `ops/DOMAINS.md`.
