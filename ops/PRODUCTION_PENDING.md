# Pendências de produção: harden-edge-security-p0

Estas ações não podem ser feitas pelo código. Dependem de acesso ao servidor,
ao DNS, às variáveis de ambiente de produção ou de uma decisão de operação.
Execute na ordem indicada. Itens marcados como **bloqueante** impedem o uso
seguro da mudança em produção.

## 1. Antes do deploy

- [ ] **Bloqueante — backup do banco.** Rode `ops/backup-sqlite.sh` e confirme o
      arquivo gerado. As migrações `011` e `012` alteram tabelas existentes.
  - `011` invalida todos os tokens de reset não usados e apaga o texto plano
    deles. Usuários que pediram reset antes do deploy precisam pedir de novo.
  - `012` marca os domínios já vinculados como legado, com carência.
- [ ] **Bloqueante — credenciais de admin.** Defina `ADMIN_USERNAME` e
      `ADMIN_PASSWORD` (mínimo de 8 caracteres) no ambiente de produção, fora do
      repositório (ver `ops/SECRETS.md`). Sem isso o edge não cria o super usuário e
      registra `super user not seeded`. Essa mensagem é o sinal de que faltou
      configurar. Não existe mais senha padrão.
  - Observação: o `.env` local de desenvolvimento tem senha de 6 caracteres, abaixo do
    mínimo. Ele não semeia admin neste ambiente. A conta que já existe no banco
    continua funcionando.
- [ ] **Bloqueante — `DEPLOY_SECRET`.** Confirme que o segredo do deploy está
      injetado pelo ambiente e que não está no repositório. Se o valor de
      desenvolvimento tiver sido usado em algum lugar exposto, troque-o e atualize o
      cliente de deploy no mesmo momento.
- [ ] **Relógio dos clientes de deploy.** Timestamps mais de 60 s à frente do servidor
      são rejeitados (`DEPLOY_MAX_FUTURE_SKEW`). Confirme NTP nas máquinas que assinam
      deploys.
- [ ] **Proxy TLS.** O HSTS depende de `TLS_TERMINATED=true` ou de
      `X-Forwarded-Proto: https` vindo de um terminador em loopback (`EDGE_BIND=127.0.0.1`).
      Confirme qual dos dois vale no Caddy de produção. Se nenhum for verdadeiro, o
      HSTS não sai.

## 2. Deploy e migrações

- [ ] Faça o deploy com `CSP_ENFORCE` ausente ou `false`. A política sai como
      `Content-Security-Policy-Report-Only`. Isso é intencional nesta etapa.
- [ ] Faça o deploy com `DOMAIN_VERIFICATION_ENFORCE=false`.
- [ ] Confirme nos logs do primeiro boot que a migração `012` rodou e que os
      domínios antigos receberam prazo de carência.
- [ ] Rode a suíte E2E contra o binário de produção ou de staging:
      `python3 -m unittest tests.test_platform_api tests.test_migrations tests.test_edge_hardening`.
      Observação: `test_26_identical_passwords_have_distinct_hashes` falhou uma vez
      durante o desenvolvimento e não foi reproduzido em três rodadas seguintes. Se
      aparecer de novo, investigue antes de liberar.
- [ ] Meça a latência de login. O custo de hash subiu para 20000 rounds, e cada login
      de conta com hash antigo faz um rehash único. Ajuste `PASSWORD_HASH_ROUNDS` só
      se o p99 estiver fora do aceitável. O piso de 12000 continua imposto no código.

## 3. Ativações que dependem de decisão

- [ ] **CSP em enforce.** Depois de observar o Report-Only em produção por um período
      razoável, defina `CSP_ENFORCE=true`. A validação no navegador foi feita em
      ambiente local, com este build. Em produção, repita a checagem do painel e de um
      site gerado. Se algo quebrar, volte para `false`. Isso não exige deploy.
      **Critério de saída** (change `enforce-csp-policy`): a tela "Revisões e segurança" do painel (ou
      `GET /api/admin/csp-reports`) mostra contagens por diretiva e origem; ative quando não surgir
      violação nova por 7 dias seguidos. Atenção: enquanto os sites tiverem `unsafe-inline` (bloco
      `window.SITE_DATA` e estilo da cor do cabeçalho), a política dos sites protege menos do que a do painel.
- [ ] **Domínios: fim da carência.** Quando a carência de `DOMAIN_VERIFICATION_GRACE_DAYS`
      (padrão 7) acabar, defina `DOMAIN_VERIFICATION_ENFORCE=true`. Antes disso, avise
      os donos de domínios que ainda estão `pending`, porque eles vão parar de ser
      servidos. O rollback é voltar a flag para `false`.
- [ ] **Resolver DNS do host.** A verificação usa o resolvedor do sistema. Confirme que
      o edge alcança o DNS de saída. Teste com um domínio de staging: publique o TXT
      `_superserver.<domínio>`, chame `POST /api/domains/<domínio>/verify` e confirme
      `result: published`.
- [ ] **Monitorar o custo da verificação.** O `verify` sob demanda roda na requisição
      e pode segurar um worker até o timeout do resolvedor, por até 2 tentativas.
      Acompanhe a latência de `/api/domains/*/verify` nas primeiras semanas.

## 4. Pós-deploy e limpeza

- [ ] **Arquivo `.env` local.** Ele continua no disco com as credenciais de
      desenvolvimento. Decida se deve ser removido da máquina de build ou mantido.
      Não há ação automática neste repositório.
- [ ] **Rotação de credenciais.** Se houver dúvida de que `ADMIN_PASSWORD` ou
      `DEPLOY_SECRET` de desenvolvimento circularam, troque-os. O procedimento está em
      `ops/SECRETS.md`.
- [ ] **Painel de domínios.** O painel administrativo ainda não mostra o registro TXT
      nem o status de verificação. Hoje essas informações saem só pela API
      (`GET /api/domains`). Isso é trabalho de produto, não de deploy.
- [ ] **Bibliotecas do painel.** O painel carrega Vue e Tailwind de CDNs e, por isso,
      usa `'unsafe-eval'` na política de `/admin`. A melhoria é servir essas
      bibliotecas pelo próprio edge e remover a exceção.
- [ ] **Commit e revisão.** Os arquivos desta mudança estão no branch
      `harden-edge-security-p0`. Faça revisão antes de fazer merge em `main`.

## 5. Como verificar que está tudo certo

| Verificação | Comando ou sinal esperado |
| --- | --- |
| Headers de segurança | `curl -sI https://<host>/healthz` mostra `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy` e `Content-Security-Policy-Report-Only` |
| HSTS só em HTTPS | `Strict-Transport-Security` aparece em HTTPS e não aparece em HTTP |
| Domínio pendente não é servido | `curl -H "Host: <dominio-pendente>" http://127.0.0.1:8080/` retorna 404 sem corpo |
| Reset não vaza token | `grep -c "rst_" <log>` retorna 0 após um pedido de reset |
| Super usuário criado | log sem `super user not seeded` no primeiro boot |

## Deploy automático da `main` (add-auto-deploy-on-main)

Itens manuais no servidor, antes do primeiro deploy automático. Detalhes em `ops/DEPLOY.md`.

- [ ] Criar o usuário `deploy` sem login interativo e a estrutura `/opt/superserver/{releases,shared/output,shared/logs,shared/state}` com dono `deploy`.
- [ ] Mover o banco atual para `/opt/superserver/shared/hosting_admin.sqlite` e criar `shared/deploy.conf` com `HEALTH_PORT=8080`.
- [ ] Instalar `ops/superserver-edge.service` em `/etc/systemd/system/` e habilitar o serviço (depois do primeiro deploy, quando `current` existir).
- [ ] Regra de `sudoers` para o usuário `deploy`: apenas `systemctl start|stop|restart|status superserver-edge`, sem senha.
- [ ] Instalar o runner self-hosted do GitHub como usuário `deploy`, com a label `superserver-prod`, restrito a este repositório.
- [ ] Primeiro deploy manual via `workflow_dispatch` na janela combinada (22h), com o rollback verificado.
- [ ] Push de teste na `main` confirmando o deploy automático; push que quebra o boot confirmando o rollback automático.

