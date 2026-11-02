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

Ver `ops/PRODUCTION_PENDING.md`, seção de deploy automático. Resumo:

1. Criar o usuário `deploy` e a estrutura de diretórios.
2. Mover `hosting_admin.sqlite` para `/opt/superserver/shared/`.
3. Instalar a unidade systemd `superserver-edge` (ver `ops/superserver-edge.service`).
4. Instalar o runner com a label `superserver-prod` como usuário `deploy`.
5. Rodar o deploy manualmente pelo `workflow_dispatch`, na janela combinada.
6. Fazer um push de teste e confirmar o deploy automático.

## Falhas comuns

- **Candidato não responde:** veja `/opt/superserver/shared/logs/candidate.log`. A
  release é apagada e o serviço vivo continua na versão anterior.
- **Rollback falhou:** o serviço não responde nem na versão anterior. Veja
  `journalctl -u superserver-edge -n 100` e corrija manualmente antes de qualquer novo
  deploy.
- **Runner offline:** o job fica pendente. Verifique o serviço do runner no servidor.

## Roteamento por host (admin / usuário / sites)

Antes de ativar `HOST_ROUTING_ENFORCE=true`: DNS dos três nomes publicado, wildcard emitido (veja
`ops/TLS.md`) e avisos `host-routing:` do boot resolvidos. A webhook `/deploy` continua no host
`SUPERSERVER_HOST`, que não é bloqueado pela superfície. Rollback: `HOST_ROUTING_ENFORCE=false`.
Detalhes e tabela de hosts em `ops/DOMAINS.md`.
