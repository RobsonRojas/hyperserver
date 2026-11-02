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

## Pagamentos com Stripe

Assinaturas pagas usam o Checkout e o Customer Portal hospedados da Stripe; dados de cartão nunca chegam
ao servidor. A integração fica desligada até `STRIPE_ENABLED=true`: desligada, as rotas de pagamento
respondem `503` e planos e limites continuam como estão (esse é o rollback).

1. **Chaves** em `/etc/superserver/edge.env` (nunca no repositório): `STRIPE_SECRET_KEY`,
   `STRIPE_WEBHOOK_SECRET`, `PANEL_URL` e um `STRIPE_PRICE_<PLANO>` por plano pago
   (`pro-plus` vira `STRIPE_PRICE_PRO_PLUS`). Comece em modo teste (`sk_test_…`).
2. **Webhook**: no painel da Stripe, endpoint `https://<host>/api/webhooks/stripe` com os eventos
   `checkout.session.completed`, `customer.subscription.created|updated|deleted`, `invoice.paid`,
   `invoice.payment_failed` e `charge.refunded` (este desfaz a comissão de afiliado da fatura). Localmente: `stripe listen --forward-to localhost:8080/api/webhooks/stripe`.
3. **Planos**: crie o plano (`POST /api/admin/plans` e `/versions`) com o mesmo código do `STRIPE_PRICE_*`.
   Um plano sem preço configurado não pode ser assinado online. Um plano com código `free`, se existir,
   é o destino de quem cancela; sem ele a conta volta ao plano `legacy`.
4. **Reconciliação**: automática uma vez por dia; no painel de administração, "Sincronizar com a Stripe"
   atualiza uma conta na hora. Eventos duplicados são ignorados e a Stripe é sempre consultada de novo
   antes de gravar, então a ordem de chegada não importa.
5. **Pagamento falhou**: a conta vai para `past_due` (carência `BILLING_GRACE_DAYS`, 7 por padrão) e o
   usuário recebe e-mail; passada a carência, `suspended`. Pagar regulariza sozinho.
6. **Estorno e reembolso** são feitos no painel da Stripe; a próxima sincronização reflete o estado.
7. A Stripe consta na lista pública de subprocessadores (`ops/privacy/subprocessors.yaml`).

## Programa de indicação

Desligado por padrão (`REFERRALS_ENABLED=true` liga). Cada usuário tem um código e o link
`PANEL_URL?ref=<código>`; o cadastro guarda a atribuição, que não muda depois. A recompensa
(`REFERRAL_REWARD_CENTS`, crédito de assinatura sem valor em dinheiro) só sai quando a primeira fatura do
convidado é paga, uma única vez, respeitando `REFERRAL_MONTHLY_CAP` por indicador e por mês. O desconto do
convidado é um cupom da Stripe (`STRIPE_REFERRAL_COUPON`). Autoindicação (mesmo e-mail, `+tag`, ou mesmo domínio
corporativo) fica em revisão e nunca recebe recompensa; veja em `GET /api/admin/referrals?status=review`.
Rollback: desligar a flag (créditos já concedidos permanecem).

## Selo "Feito com" nos sites

Desligado por padrão (`BADGE_ENABLED=true` liga; `PLATFORM_URL` é o destino do link). O selo aparece no fim de
todas as páginas dos sites cujo plano não tem a feature `remove_badge`; contas do plano interno `legacy` nunca
mostram o selo. Mudar de plano (pelo admin ou pela Stripe) e criar um site enfileiram a atualização, e o
link leva o código de indicação do dono quando o programa de indicação está ligado. Para aplicar a sites já
existentes depois de ligar a flag, o administrador chama `POST /api/admin/badge/refresh` (enfileira todos os
sites); o `rerender-all` não serve para isso, porque regera a partir dos dados guardados.
Rollback: `BADGE_ENABLED=false` e `rerender-all` (o motor, com a flag desligada, regera as páginas sem o selo).

## Páginas de segmento, guias e galeria

Públicas, sem flag: `/segmentos/`, `/segmentos/<modelo>/`, `/guias/`, `/guias/<guia>/`, `/galeria/` e
`/sitemap-marketing.xml`, geradas por `segment_pages.py` em `output/.marketing` (reconstruídas na primeira
requisição e a cada mudança de opt-in; um modelo novo no catálogo ganha página sozinho). `PLATFORM_URL` define o
endereço canônico. A galeria só mostra sites cujo dono marcou "Mostrar na galeria pública", publicados e não
suspensos. Depois do deploy, envie `https://<domínio>/sitemap-marketing.xml` ao Google Search Console.

## Programa de afiliados

Desligado por padrão (`AFFILIATES_ENABLED=true`). Quem quer indicar clientes pede a participação na tela
"Afiliados"; o administrador aprova em "Gestão de afiliados" e o afiliado recebe o link `PANEL_URL?aff=<código>`.
Cada fatura paga de um indicado rende `AFFILIATE_PERCENT`% (padrão 20) ao afiliado por `AFFILIATE_MONTHS` meses
(padrão 12) após a atribuição; estorno gera lançamento negativo. A primeira atribuição vale: quem entrou por um
link de indicação não passa a ser de afiliado. Fechamento: depois que o mês termina, "Fechar mês" (AAAA-MM) cria o
pagamento de cada afiliado com saldo positivo; o pagamento é feito por fora e registrado com uma referência
("Marcar como pago"). Tributação e termos do programa ficam a cargo das partes. Rollback: desligar a flag.

## Relatório mensal por e-mail

Desligado por padrão (`SITE_REPORT_ENABLED=true`; exige o SMTP configurado, como os outros e-mails). A cada 6 horas
o processo mestre verifica o mês anterior e envia, por site, no máximo um relatório (visitas, páginas mais vistas
e contatos, com comparação ao mês anterior), até `SITE_REPORT_BATCH` sites por passada. A tabela `report_sends`
guarda um registro por site e mês, então repetir a execução não duplica; falha de entrega tenta de novo na passada
seguinte, até 5 vezes. Site sem visitas nem contatos recebe só uma mensagem curta, no máximo a cada 3 meses. O
dono desliga na tela do site ou pelo link do e-mail (sem login). Teste de envio: o administrador chama
`POST /api/admin/reports/run`. Rollback: desligar a flag.

## Compartilhar no WhatsApp

Sem flag nem configuração. Na tela do site, o dono edita a mensagem e abre o WhatsApp (`wa.me`), com a opção de
incluir o link de indicação quando o programa está ativo. A caixa "Mostrar um botão de compartilhar no próprio
site" (desligada por padrão; `POST /api/sites/<domínio>/share`) acrescenta às páginas um link estático
`wa.me`, sem script nem rastreador; sites existentes não mudam até o dono ligar. Rollback: o dono desliga a caixa.

## Google Tag Manager, Meta Pixel e SEO por página

Ligado por padrão (`TRACKING_ENABLED=false` desliga). Na tela do site, o dono informa só o ID do contêiner
(`GTM-XXXXXXX`) e/ou o do Pixel (números); a plataforma gera o carregador (`tracking.js`) e um aviso de cookies em
todas as páginas. Nada é pedido ao Google nem ao Meta antes de o visitante aceitar, e a escolha fica no
navegador (`ss_consent`). Com o rastreamento ativo, o formulário de contato é enviado na própria página e
dispara `Lead` (Pixel) e `generate_lead` (dataLayer) quando a plataforma confirma o recebimento. Enquanto a
flag está ligada, a política CSP dos sites também permite `googletagmanager.com`, `connect.facebook.net` e
os endereços de medição (a política é global, não por site); com `CSP_ENFORCE=true` isso é necessário para o
Pixel e o GTM funcionarem. Sites existentes só mudam quando o dono salva um ID.

SEO por página: título (até 70), descrição (até 160), imagem (https) e `noindex` em `site.seo.pages`, pela tela
"SEO das páginas" ou por `PUT /api/sites/<domínio>/seo` com `{"pages": {...}}`. Sem valor próprio vale o
conteúdo da página e depois o padrão do site; páginas `noindex` saem do `sitemap.xml`. Títulos das páginas de
item passam a ser `Item — Site` no próximo render (`rerender-all` aplica aos sites já publicados). Rollback:
remover os IDs, ou `TRACKING_ENABLED=false` e `rerender-all`.

## Responsividade

Todo site gerado carrega `base.css` (do motor) antes do `style.css` do template: mobile-first, imagens contidas,
alvos de toque de 44px, menu recolhível sem JavaScript (caixa de seleção + rótulo) e peças da plataforma (selo,
aviso de cookies, WhatsApp) por classes `ss-*`. O painel colapsa a navegação em "Menu" abaixo de 768px e as tabelas
rolam dentro do próprio contêiner. Sites já publicados mudam com `rerender-all`.

Para criar um template responsivo: não repita reset, tipografia nem menu (vêm da base); use grades com
`repeat(auto-fill, minmax(min(100%, 16rem), 1fr))`, regras base para tela estreita e `@media (min-width: 720px)`
para ampliar; não fixe larguras em `px` no conteúdo. O teste `tests/browser/responsive_check.mjs` mede, em 320,
375, 768 e 1280px, rolagem horizontal, `viewport` e alvos de toque; inclua o novo template na lista `pages`.
