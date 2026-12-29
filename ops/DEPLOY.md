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

## Ligar o deploy automático com um comando

No servidor de produção, com `gh auth login` feito por um administrador do repositório:

```bash
ops/enable-auto-deploy.sh --dry-run   # só mostra o plano
ops/enable-auto-deploy.sh             # pede confirmação; --yes para não perguntar
```

Faz, na ordem e pulando o que já está pronto: provisiona o servidor (`setup-and-deploy.sh setup`), garante `CRM_MASTER_KEY` e
`DEPLOY_SECRET` no `edge.env` (gera só se faltarem; **guarde uma cópia da `CRM_MASTER_KEY` fora do servidor**), faz um backup do banco
(SQLite ou Postgres), instala o runner `superserver-prod` como serviço, liga `DEPLOY_ENABLED=true` (só com o runner online), dispara o
primeiro deploy da `main` e roda `setup-and-deploy.sh verify`. A migração do Postgres (037, 038) roda dentro do `deploy-release.sh`,
no candidato, antes da troca. Variáveis para pular etapas: `SKIP_BACKUP`, `SKIP_RUNNER`, `NO_GATE`, `SKIP_DISPATCH`.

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

## Limites de taxa das rotas de cobrança e configuração

As rotas que chamam a Stripe (`/api/billing/checkout`, `/portal`, `/subscription/*`) e as gravações que
re-renderizam o site (tracking, compartilhamento, relatório, galeria, SEO) têm limite por usuário, no mesmo
mecanismo das demais (`EDGE_RATE_LIMIT_MAX` vezes a escala). `BILLING_RATE_SCALE` (padrão 0,3, ou 9 por
minuto) e `SETTINGS_RATE_SCALE` (padrão 0,5). Passou do limite: `429` com `Retry-After: 30`. Para afrouxar,
aumente a escala; leituras não são limitadas.

## Tela do site: configurações em uma chamada

`GET /api/sites/<domínio>/settings` devolve tracking, WhatsApp, SEO das páginas, relatório e galeria. O resumo
do motor fica em `site_settings_cache`, válido enquanto a página inicial do site mantém o mesmo `mtime`; qualquer
publicação (configuração, edição de conteúdo, IA) renova na leitura seguinte. Na primeira abertura depois de uma
mudança o site é renderizado uma vez; reabrir não inicia processo nenhum.

## Eventos da Stripe fora de ordem e pendentes

Um evento cuja conta não pôde ser resolvida (por exemplo, `invoice.paid` antes do `checkout.session.completed`)
fica pendente: o webhook responde `503` e a Stripe reenvia. Depois de 5 tentativas o evento é encerrado com a nota
`abandoned` e deixa de ser reenviado. Uma varredura diária reprocessa os pendentes com mais de 1 hora;
`POST /api/admin/billing/reconcile` (administrador) roda a reconciliação e a varredura na hora.

## Observabilidade de cobrança e crescimento

Em `GET /metrics?format=prometheus`: `superserver_billing_events_total{result=applied|duplicate|invalid|pending}`,
`superserver_provider_calls_total{result=ok|error}`, `superserver_site_reports_total{result=sent|failed}`,
`superserver_csp_reports_total`, `superserver_billing_events_pending`,
`superserver_billing_events_oldest_pending_age_seconds`, `superserver_site_refresh{status}` e os carimbos
`superserver_last_reconcile_timestamp_seconds` e `superserver_last_report_pass_timestamp_seconds`. Os rótulos são só
classes de resultado, nunca conta, site ou evento. Alertas sugeridos: `oldest_pending_age_seconds > 3600`;
`increase(superserver_provider_calls_total{result="error"}[15m]) > 5`; `time() - last_reconcile_timestamp_seconds > 172800`
com a Stripe ligada; `superserver_site_refresh{status="failed"} > 0`; `increase(superserver_site_reports_total{result="failed"}[1h]) > 3`.

## Verificação dos pagamentos e homologação

`./ops/setup-and-deploy.sh verify` tem uma seção "payments" (`ops/verify_payments.py`, somente leitura): formato
das chaves e do segredo do webhook, modo teste ou produção coerente com os preços, existência de cada
`STRIPE_PRICE_*` na Stripe, se a rota do webhook recusa uma chamada sem assinatura e se a reconciliação e os
relatórios estão em dia. Chave de produção ao lado de preços de teste, ou preço inexistente, dão FAIL com o nome do plano.

Roteiro de homologação em modo teste: 1) `stripe login` e `stripe listen --forward-to
http://127.0.0.1:<porta>/api/webhooks/stripe` (copie o `whsec_…` para `STRIPE_WEBHOOK_SECRET`); 2) `verify` sem FAIL;
3) assine pelo painel com o cartão `4242 4242 4242 4242` e confira plano, fatura e recibo; 4) `stripe trigger
invoice.payment_failed` e veja o estado `past_due`; 5) troque de plano e cancele ao fim do ciclo; 6) `stripe trigger
charge.refunded` e veja a reversão de indicação ou comissão. Testes de contrato opcionais, contra o modo teste:
`STRIPE_CONTRACT_KEY=sk_test_… STRIPE_CONTRACT_PRICE=price_… STRIPE_CONTRACT_PRICE_2=price_… python3 -m unittest discover -s tests/contract -v`.

## Ativos do painel

O painel não usa mais CDN: o Vue (3.5.13) e o CSS do Tailwind (3.4.17, só com as classes usadas) ficam em
`admin-panel/vendor/`, versionados. Depois de mudar classes ou a versão: `admin-panel/build/build.sh` (precisa de
node e rede uma vez) e commite o resultado; a CI roda `build.sh --check`. A política do painel ainda permite
`unsafe-eval`, porque o Vue compila o template no navegador (change `self-host-and-pin-panel-assets`, itens abertos).

## Acessibilidade

`tests/browser/a11y_check.mjs` roda o axe-core (4.10.2, versionado em `tests/browser/vendor/`) nas páginas dos
templates, da plataforma e do painel, em 375 e 1280px, e falha em violação grave ou crítica. Exceções aceitas ficam
em `tests/browser/a11y_exceptions.json`, cada uma com `rule`, `page` (prefixo do rótulo) e `reason`; hoje está vazia.

## Indicação: estorno, revisão e cartão

`charge.refunded` desfaz a recompensa (lançamento negativo no livro-razão, estado `reversed`). Casos em `review`
(mesmo e-mail, mesmo domínio corporativo ou mesmo cartão) aparecem em "Revisões e segurança": aprovar libera a
recompensa se o convidado já pagou; recusar encerra sem recompensa. Do cartão guarda-se só o hash SHA-256, e a
consulta à Stripe acontece uma vez por conta pagante.

## Relatório mensal: descadastro e dados

O link do e-mail abre uma página de confirmação (o `GET` não muda nada, porque leitores de e-mail abrem links);
o botão faz o `POST` e há "voltar a receber". Os relatórios levam `List-Unsubscribe` e `List-Unsubscribe-Post`
(um clique no cliente de e-mail). O relatório soma também os eventos ainda não consolidados, então o último dia do
mês entra mesmo quando o envio roda no dia 1.

## Conferir se a IA do agente responde

O agente de IA do painel só entende frases complexas se a chave do provedor for aceita. Para conferir, no servidor:

```
sudo ops/check-llm.sh
```

Imprime `ok` ou o motivo (`HTTP 401 - the API key was refused`, `model '...' does not exist`, `unreachable`) e **nunca** a chave. Saída 0 = responde, 1 = recusou ou não respondeu, 3 = IA desligada ou sem chave. O `setup-and-deploy.sh verify` roda o mesmo teste e só avisa, sem falhar o deploy. Id do modelo: a API usa hífen (`claude-haiku-4-5`); o padrão do código e o `edge.env` antigo com ponto (`claude-haiku-4.5`) são aceitos e convertidos.

## Compressão do prompt do customizador de LLM

Desligada (`LLM_COMPRESSION=off`). `compact` reduz cerca de 15% dos tokens de entrada sem dependência; `headroom` só
depois de `python3 tests/run_eval.py --compare-compression` com chave real dizer `ENABLE` (a biblioteca ocupa cerca de
305 MB: `pip install -r ai-landing-engine/requirements-headroom.txt`, fora do `requirements.txt` padrão). O `verify` tem a
seção "llm compression" e só avisa. Detalhes, medições e privacidade em `ai-landing-engine/LLM_SETUP.md` (3.5).
Reverter: `LLM_COMPRESSION=off` no `edge.env` e reiniciar.

## CRM por site (change add-crm-module)

O CRM guarda os contatos que os visitantes enviam pelos formulários de cada site, **cifrados** (AES-256-GCM), em um
banco da plataforma (tabelas `crm_records` e `crm_rec_index`, isoladas por `site_domain`). Até a change
`migrate-sqlite-to-postgres` eram arquivos SQLite por site em `CRM_DATA_DIR`; esse diretório só é lido hoje por
`ops/pg_migrate.py crm-import`, para trazer dados antigos.

1. **Gerar a chave mestra** (uma vez) e guardá-la no `/etc/superserver/edge.env`:
   `openssl rand -hex 32` → `CRM_MASTER_KEY=<64 caracteres>`. Mantenha uma **cópia fora do servidor** (gerenciador de
   senhas). Sem a chave, os registros não se recuperam: é a garantia do desenho, não um defeito. Não cole a chave em chat
   nem em commit.
2. Os registros vão no banco da plataforma (SQLite em desenvolvimento, Postgres em produção), cifrados por registro; o
   backup do banco só serve com a chave do mesmo momento ou posterior. Não há mais arquivo nem diretório por site.
3. `./ops/setup-and-deploy.sh verify` confere a chave (formato, força) e o `DEPLOY_SECRET` (assina os formulários); se
   `CRM_DATA_DIR` ainda existir (dados antigos), confere as permissões dele. Ele nunca imprime a chave.
4. Depois de ligar: `rerender-all`, para os sites com CRM ligado ganharem o formulário.
5. **Reversão**: `CRM_ENABLED=false` e reinício. Todas as rotas respondem 404 e os dados ficam intactos.
6. **Rotação da chave mestra**: ponha a chave nova em `CRM_MASTER_KEY` (com `CRM_MASTER_KEY_VERSION` maior) e a antiga em
   `CRM_MASTER_KEY_PREVIOUS` (+ `_VERSION`), reinicie, rode `POST /api/admin/crm/rotate-master` (painel: CRM → Auditoria →
   "Reembrulhar chaves") e, com `unreadable: 0`, retire a chave antiga. Os registros não são recifrados.
   **Rotação da chave de um site**: `POST /api/admin/crm/sites/{domínio}/rotate-key` (recifra em lotes, retomável).
7. **Auditoria**: `GET /api/admin/crm/audit/verify` confere a cadeia de hash. Uma entrada alterada no banco aparece como
   quebra. As entradas guardam só identificadores, nunca valores pessoais, e nunca são apagadas pela aplicação.
8. **Plano**: a função `crm` entra nas funções liberadas por plano. O plano interno `legacy` a recebe sem linha nova
   (as versões de plano são imutáveis); planos novos precisam listar `"crm": true` em `features`.

Pendente em produção: gerar a chave, ligar, enviar um formulário real e conferir que as colunas `data`, `notes` e `meta` de `crm_records` estão cifradas.

### Assinatura de documentos (change add-e-signature-providers)

O dono do site escolhe um provedor em **CRM → Assinatura**, informa o token da API (guardado cifrado pela chave do site; o painel
nunca o mostra de volta), envia o PDF a assinar e escolhe as páginas do botão "Assinar documento". Hoje têm adaptador o **ZapSign**, o **Clicksign**, o **D4Sign**, o **Autentique** a **DocuSign** e o **gov.br** (modo manual).

- **Migração `038_esign.sql`**: em SQLite o edge aplica ao subir. **Em Postgres rode `ops/pg_migrate.py migrate` antes de reiniciar o edge novo.**
- **Webhook**: o painel mostra o endereço (`/api/esign/webhook/<domínio>/<segredo>`). O dono o cola no painel do provedor
  (no ZapSign: Configurações > Integrações > API; depende do plano). O segredo está no caminho porque o ZapSign não assina os eventos;
  o corpo do evento só indica qual documento mudou e o estado é sempre confirmado na API do provedor. Se o endereço vazar,
  reconfigure o provedor com o endereço novo: troque a chave do site (`rotate-key`) não muda o segredo, que vem da chave de índice.
- **Rede**: o edge chama o provedor diretamente (C++, sem Python); precisa de saída HTTPS para o provedor (`api.zapsign.com.br`; sandbox em `sandbox.api.zapsign.com.br`, a confirmar na conta).
  O ZapSign devolve o PDF assinado por um link que vale 60 minutos; o edge baixa na hora e, se falhar, tenta de novo (`ESIGN_RECONCILE_SECONDS`).
- **Clicksign**: a API v3 não devolve link de assinatura, então o visitante assina num *widget embutido* na própria página (o script vem de
  `cdn-public-library.clicksign.com` e o quadro de `app.clicksign.com` / `sandbox.clicksign.com`; a CSP das páginas de site já permite esses hosts).
  A conta precisa ter a **API de Envelopes liberada** (sem isso a API responde 503; peça ao suporte do Clicksign) e a autenticação `embedded_signature`.
  O Clicksign **não permite consultar documentos periodicamente**: o edge não faz polling dele, o estado só muda quando o webhook chega.
  Cadastre o webhook (endereço mostrado no painel) com **todos os eventos**; o estado é sempre relido na API. O IP de origem dos webhooks
  é 34.204.113.69 (produção) e 3.232.199.65 (sandbox), se quiser liberar só eles no firewall. Token no cabeçalho `Authorization`, sem `Bearer`.
  O nome do visitante precisa ter ao menos duas palavras. O host de produção da API (`app.clicksign.com`) é hipótese a confirmar no sandbox.
- **D4Sign**: informe o token da API (Conta > Dev API), o **UUID do cofre** onde os documentos serão guardados e, só se a conta exigir, a chave de
  criptografia (`cryptKey`). O D4Sign recebe as credenciais **na URL**; o edge nunca as registra em log nem em erro. O visitante assina num quadro do
  próprio D4Sign dentro da página (a CSP já permite `secure.d4sign.com.br` e `sandbox.d4sign.com.br`). O webhook chega em form-data: ative o Webhook 2.0 do
  cofre (Opções da conta > Dev API > Webhook) com o endereço mostrado no painel; sem webhook, a reconciliação confere o estado a cada
  `ESIGN_RECONCILE_SECONDS`. O host do quadro no sandbox (`sandbox.d4sign.com.br`) e o uso sem CPF (`foreign: "1"`) são hipóteses a confirmar no sandbox.
- **Autentique**: informe o token da API (Autentique > Desenvolvedores > Chaves de API). Teste: o sandbox é o argumento `sandbox: true`, no mesmo host e
  com o mesmo token; documentos de teste não gastam créditos e somem em alguns dias. O visitante abre o link de assinatura (`assina.ae`) e o Autentique
  também lhe envia o convite por e-mail. Cadastre o webhook no painel do Autentique (Desenvolvedores > Webhooks) com o endereço mostrado aqui e os eventos
  `document.finished`, `signature.accepted` e `signature.rejected`; sem webhook, a reconciliação confere o estado a cada `ESIGN_RECONCILE_SECONDS`.
- **DocuSign**: autenticação JWT **por dono de site**. O dono cria uma Integration Key (JWT) no painel de desenvolvedor da DocuSign, gera o par de chaves RSA
  (2048 bits ou mais) e informa no painel a chave de integração, o ID do usuário (GUID), a chave privada e, se quiser, o ID da conta (vazio usa a conta padrão).
  O usuário autoriza a chave **uma vez** abrindo `https://account.docusign.com/oauth/auth?response_type=code&scope=signature%20impersonation&client_id=<chave>&redirect_uri=<endereço cadastrado>`
  (teste: `account-d.docusign.com`); sem isso a DocuSign recusa com `consent_required` e a solicitação fica em "error". O edge guarda a chave privada cifrada e o
  token de acesso só em memória. **O PDF precisa conter o texto `/sn1/`** onde a assinatura deve ficar (pode ser branco): sem ele a DocuSign recusa o envelope.
  Estado: cadastre um Connect no formato JSON com o endereço mostrado no painel; sem Connect, a reconciliação confere a cada `ESIGN_RECONCILE_SECONDS`. O visitante volta ao site
  depois de assinar. O PDF assinado e o Certificado de Conclusão ficam anexados ao registro. O formato exato do Connect JSON e o retorno ao site são hipóteses a confirmar no sandbox.
- **gov.br (modo manual)**: não há API de assinatura do gov.br para empresas. Não precisa de credencial. O visitante baixa o documento, assina no Assinador gov.br
  (`https://assinador.iti.br`, conta nível prata ou ouro) e envia o PDF assinado, que vira anexo do registro. **A conferência é só estrutural**: o sistema
  confere que o PDF tem uma assinatura digital, mas não a verifica criptograficamente; o dono valida em `https://validar.iti.gov.br` (o painel e a auditoria avisam).
  A auditoria também registra `same_document=yes|no` (se o arquivo contém o documento oferecido). O pedido vale 72 horas (`ESIGN_GOVBR_HOURS`). Não há webhook
  nem consulta periódica, e os pedidos gov.br não são criados pela rota do painel (só pelo botão do site).
- **Limites** (`edge.env`; ver `.env.example`): `ESIGN_SITE_HOURLY` (30) pedidos por site por hora, porque cada clique gasta a cota do dono
  no provedor; `ESIGN_TOKEN_SECONDS` (600) vida do token de uso único do botão.
- **Dados**: o visitante vira um registro do CRM (formulário "esign") com o consentimento; o PDF assinado vira anexo desse registro e entra
  na cota de anexos do site. Backup do banco inclui as credenciais cifradas: guarde a `CRM_MASTER_KEY` junto.
- **Depois do deploy**: `rerender-all` para os sites existentes não é necessário; o botão só aparece nos sites cujo dono configurou o provedor.

### Anexos nos formulários do CRM (change add-two-screen-intake-template)

Um formulário pode ter campos do tipo `file`. Os arquivos ficam na tabela `crm_attachments`, com **nome e conteúdo cifrados**
pela chave do site e presos ao registro (um blob copiado para outro registro ou site não abre). Não há arquivo em disco.

- **Migração `037_crm_attachments.sql`**: em SQLite o edge aplica ao subir. **Em Postgres ele recusa subir com migração pendente**:
  rode `ops/pg_migrate.py migrate` antes de reiniciar o edge novo. Recompile o `edge_host`; um binário anterior não conhece a tabela
  e apagaria registros deixando anexos órfãos.
- **Limites** (todos em `edge.env`; ver `.env.example`):
  - `CRM_MAX_UPLOAD_BYTES` (padrão 8 MB): maior envio multipart. O teto real é o menor entre ele e `EDGE_MAX_BODY_BYTES` (padrão 8 MB),
    que a camada HTTP aplica antes de qualquer rota. Para aceitar mais, suba **os dois**, e confira o limite de corpo do proxy
    (Caddy/nginx) na frente. Acima do teto HTTP o cliente pode ver a conexão resetada em vez de um `413`.
  - `CRM_SITE_STORAGE_BYTES` (padrão 256 MB): soma dos anexos por site. Acima dela o envio recebe `507` e a recusa aparece na auditoria do dono.
  - Por campo, o dono define quantidade (1 a 5) e tamanho (até 10 MB) no editor de formulários; no máximo 10 arquivos por envio.
- **Tipos aceitos**: PDF, PNG, JPEG, DOCX, XLSX e TXT, decididos pelos **primeiros bytes** do arquivo (o tipo e a extensão que o cliente
  declara são ignorados). **Não há varredura de malware**: o risco é contido por lista fechada, cifra, download sempre como anexo
  (`application/octet-stream`, `nosniff`, CSP `sandbox`) e nenhuma execução no servidor. Se o cliente exigir antivírus, é trabalho à parte (ClamAV).
- **Download**: só o dono do site ou um administrador, pelo painel (CRM → Abrir → Baixar). Cada download vai para a auditoria (ids,
  tipo e tamanho, nunca nome nem conteúdo).
- **Ciclo de vida**: os anexos somem junto com o registro (apagar, apagar em lote, retenção do formulário, apagar o site) e são
  recifrados na rotação de chave do site. Atenção ao **backup**: o banco passa a crescer com os anexos; dimensione o disco e o tempo do dump.
- **Reversão**: `CRM_ENABLED=false` mantém tudo intacto. Para só impedir novos arquivos, retire os campos `file` dos formulários.
- **Template `triagem`** (duas telas, dois botões): depois de criar o site, abra CRM → Formulários e use "Criar formulários da triagem".
  Até lá os botões aparecem como "Indisponível no momento".

## Escala: drenagem, limite compartilhado, locks e releases (change plan-scale-out)

Veja `docs/cluster.md` (o que existe, o que não existe, operação e reversão) e `docs/capacity.md` (limites medidos).
Alertas de capacidade: `ops/alerts/capacity.rules.yml`. Na parada do serviço, `SIGTERM` esvazia o nó: `/healthz` passa a
responder 503, o pedido em curso termina e o processo sai; ajuste `DRAIN_GRACE_SECONDS` ao intervalo de verificação do
balanceador.

### Sites enviados como releases (change publish-uploaded-sites-as-releases)

Com `RELEASES_ENABLED=true`, upload e edições do agente deixam de gravar só no disco do nó que atendeu o pedido: cada
publicação grava um release imutável no storage e move o ponteiro `ACTIVE.json`. Assim o site aparece nos outros nós
depois do `sync` e pode ser servido por qualquer um deles.

1. **Escolha o storage.** `STORAGE_BACKEND=local` usa `RELEASES_DIR` (padrão `<output>/.releases`) e só replica entre nós
   se esse diretório estiver num volume compartilhado. Para nós com discos próprios, use `STORAGE_BACKEND=s3` com
   `S3_ENDPOINT`, `S3_BUCKET`, `S3_ACCESS_KEY`, `S3_SECRET_KEY` e, se precisar, `S3_REGION`. O mesmo storage precisa estar
   configurado no edge e no comando de migração abaixo.
2. **Migre os sites antigos uma vez.** Antes de ligar a flag, no nó que tem os diretórios atuais:
   `python3 ai-landing-engine/release_store.py --output ai-landing-engine/output backfill`
   Ele publica como primeiro release cada site **enviado** que ainda não tem ponteiro. Sites de template já têm release e
   são ignorados; repetir o comando não altera nada (sites com ponteiro ficam `unchanged`). O JSON mostra `publish`,
   `unchanged` ou `error` por domínio.
3. **Ligue e reinicie.** Ponha `RELEASES_ENABLED=true` no `/etc/superserver/edge.env` (mantenha `RELEASES_KEEP`, padrão 5)
   e reinicie o serviço. Confira uma publicação pelo painel: a resposta traz `release_id` e
   `release_store.py list --site <domínio>` mostra o release ativo.
4. **Sincronize os outros nós.** Cada nó precisa rodar `release_store.py --output <seu output> sync` (cron ou serviço,
   no mesmo intervalo que já usar para os sites de template). O `sync` baixa o release ativo, confere os hashes e troca o
   diretório de uma vez; se um site foi apagado, o diretório local órfão é removido.
5. **Exclusão.** Apagar um site com releases ligados remove primeiro o ponteiro e os releases e só então os arquivos
   locais e o registro. Se o storage falhar, a exclusão é abortada: o site continua no ar em vez de ressuscitar no próximo
   `sync` de outro nó.
6. **`release_error`.** Quando o upload ou a edição grava os arquivos locais mas não consegue publicar o release, a
   resposta HTTP e o painel mostram `release_error`. O site **continua sendo servido pelo nó local** com a versão nova; o
   ponteiro não andou e os outros nós seguem na versão anterior. Verifique o storage (permissão, bucket, `RELEASES_DIR`,
   disco) e repita a publicação; a próxima que der certo converge o ponteiro.
7. **Reversão.** `RELEASES_ENABLED=false` e reinício: upload e edição voltam a gravar só no disco local. Os releases e
   ponteiros existentes ficam no storage e podem ser reativados depois; nada é apagado.

## Agente de IA em ciclo: custo e arquivos

O agente de IA prepara uma prévia que o dono confirma (`LLM_AGENT_LOOP`, ligado por padrão quando há chave da Anthropic). Cada pedido
gasta mais que antes (US$ 0,02 a 0,10, contra ~US$ 0,006) e é limitado por `LLM_AGENT_MAX_STEPS`, `LLM_AGENT_MAX_USD` e
`LLM_AGENT_MAX_SECONDS`; o orçamento mensal (`LLM_MONTHLY_BUDGET_USD`) continua valendo. Para voltar ao comportamento de uma chamada
sem trocar a versão, ponha `LLM_AGENT_LOOP=false` no ambiente e reinicie o serviço.

As sessões (15 minutos) e a cópia do "Desfazer" ficam em diretórios com ponto ao lado dos sites (`.agent-sessions`, `.agent-undo`) ou em
`AGENT_STATE_DIR`. Podem ser apagados com segurança: só se perde uma prévia em andamento ou a chance de desfazer a última alteração.

## Trocar o provedor de IA para o Gemini

Edite `/etc/superserver/edge.env` e reinicie o serviço. Só Gemini: preencha `GOOGLE_AI_API_KEY`, deixe `ANTHROPIC_API_KEY` vazia e ponha
`LLM_PROVIDER_PRIMARY=gemini`. Cada provedor usa a sua própria chave; linhas vazias valem o padrão. Depois rode
`sudo ops/check-llm.sh`, que verifica o provedor escolhido e sai com 0 (ok), 1 (recusado ou sem resposta) ou 3 (IA desligada ou sem
chave). O orçamento mensal (`LLM_MONTHLY_BUDGET_USD`) passa a ser estimado com os preços do Gemini. Para voltar, restaure as linhas
anteriores do arquivo.

## Assinatura: documento enviado pela página do site

Além do documento fixo que o dono cadastra, a página do site pode mandar o **seu próprio documento** (por exemplo, uma procuração
montada no navegador) para assinatura. O endereço é `POST /api/esign/<domínio>/document`, no mesmo domínio da página (caminho relativo):

```json
{ "signer": {"name": "Maria Souza", "email": "maria@example.com"}, "consent": true,
  "document": {"name": "Procuração", "docx_b64": "<Word em base64>"},     // ou "pdf_b64"
  "dados": {"cpf": "…", "veiculo": "…"} }                                   // opcional
```

Resposta `201`: `{"sign_url": "https://…", "state": "pending"}` (ou `embed`, para provedores sem link). Erros: `403 esign_token_invalid`,
`409 esign_provider_missing | esign_token_used | esign_document_type_unsupported`, `422 esign_file_invalid | invalid_signer |
consent_required`, `429 esign_rate_limited`, `502 esign_unavailable`.

- **Só o documento e o nome e e-mail do signatário vão ao provedor.** `dados` fica no registro do CRM do site, cifrado, e o dono o
  vê no campo "Dados da ficha". Só valores simples (texto, número, sim/não) são guardados.
- **Tipos**: PDF em todos os provedores que recebem PDF; **Word só no ZapSign** (que o converte). O gov.br manual não aceita.
- **Limites**: mesma origem do site, `ESIGN_SITE_HOURLY` pedidos por hora por site (padrão 30, vale também para o documento fixo),
  limite por IP, e tamanho pelo menor entre `CRM_MAX_UPLOAD_BYTES` e `EDGE_MAX_BODY_BYTES` (8 MB; com o base64, um arquivo de uns 6 MB).
- O token de uso único (`GET /api/esign/<domínio>/token`) é opcional aqui; quando enviado em `t`, vale como no botão da plataforma.

## Trocar a página de um site publicado (ferramenta do operador)

O painel só cria sites novos a partir de um envio; não há tela para substituir um arquivo de um site que já está no ar. Quem altera
uma página existente é o agente de IA. Para publicar um arquivo pronto (por exemplo uma página revisada por você), use a ferramenta do
motor, que passa pelo mesmo caminho do agente: validador de envios, troca atômica e release, de modo que o histórico do site fica certo.

```
# no servidor, como o usuário dono dos sites (deploy)
PYTHONDONTWRITEBYTECODE=1 python3 /opt/superserver/current/ai-landing-engine/site_agent.py put-file \
    --site-dir /opt/superserver/shared/output/<dominio-do-site> --file index.html --from /tmp/pagina-nova.html --esign-ready
```

`--esign-ready` diz que o site tem um provedor de assinatura: a plataforma coloca na página o seu bloco de assinatura (escondido, com o
domínio do site) ou atualiza um bloco antigo, e a página consegue achar o endereço `/api/esign/<domínio>/document` sozinha. Sem a opção,
o arquivo é publicado como está. `PYTHONDONTWRITEBYTECODE=1` é necessário: sem ele o Python grava `__pycache__` dentro da release ativa, com o dono de quem rodou, e a limpeza de releases antigas do deploy falha com `Permission denied` (o deploy em si fica no ar, mas o job termina em erro). A saída é JSON; um arquivo recusado (tipo, tamanho, validador) não muda nada.


## Modelos de documento e páginas que assinam sozinhas

Um site com provedor de assinatura pode ter modelos de documento: um Word com marcadores de campo (duas chaves em volta do nome, em
maiúsculas) e a lista de campos. O dono gerencia os modelos no CRM (Assinatura > Modelos de documento): copia um modelo inicial
(procuração PF e PJ, contrato de serviços, LGPD, uso de imagem, hipossuficiência, locação, adesão) ou envia o seu. O Word é verificado pelo
motor (`ai-landing-engine/esign_templates.py`): zip válido, sem macros, até 2 MB, cada marcador com um campo. Para usar numa página:

```
<div data-esign-template="ID-DO-MODELO" data-esign-files="cnh=CNH;crlv=CRLV"></div>
<script src="esign-form.js" defer></script>
```

`esign-form.js` é um arquivo da plataforma, escrito na raiz do site sempre que o provedor está pronto (como o `esign.js`); a IA não o
edita. O formulário se monta sozinho, preenche o Word no navegador (sem biblioteca: usa os fluxos de zip do próprio navegador) e envia
para `/api/esign/<domínio>/document`. `data-esign-files` é opcional: os arquivos escolhidos vão para a ficha no CRM e nunca ao provedor.
Tabelas novas: `esign_templates`, `esign_webhook_stats` (migrações 039 e 040). Variável nova: `ESIGN_PAGE_MAX_BODY_BYTES` (corpo máximo
da rota `/document`, 32 MiB por padrão; as outras rotas seguem em `EDGE_MAX_BODY_BYTES`).

A rota `/document` também aceita `{"template": {"id": "<modelo>", "values": {"NOME": "..."}, "upper": ["NOME"]}}` no lugar de `document`
(exatamente um dos dois): o servidor troca os marcadores do modelo do site pelos valores (texto escapado, quebra de linha vira quebra do
Word, só as chaves do modelo contam) e envia o Word ao provedor. Marcador sem valor sai vazio, e o audit `esign_template_fill` do site
lista os nomes que ficaram vazios (nunca os valores). Modelo de outro site, id inválido ou valores que não são texto: 422
`esign_template_invalid`. Comando do motor: `esign_templates.py fill` (change `ai-edit-reaches-desmultado-quality`).

**Verificação da ligação da página (edição por IA).** Uma página do dono pode declarar a ligação com o modelo por atributos
(`data-esign-bind`, `data-esign-attach`, `data-esign-send`; lista em `ai-landing-engine/esign_wiring.py`). A borda passa os modelos do
site ao motor (`--esign-templates`) nos pedidos de edição por IA; o motor confere marcadores sem campo, seletores, anexos e o botão de
envio. Só o que a edição quebrou conta: página que já estava errada não impede uma troca de texto. No laço do agente a conferência
espera o estado final (uma ligação pela metade é normal no meio): ao chamar `finish` com a ligação aberta, o agente recebe a lista e
continua; ao confirmar a prévia, a conferência roda de novo no site de verdade e, se falhar, nada é alterado. Operador (`put-file`) e
páginas sem esses atributos não passam pela conferência.

**Script da ligação (`esign-wire.js`).** A página que declara um botão `data-esign-send="<id do modelo>"` recebe, sozinha, a tag
`<script src="esign-wire.js" defer>` (uma só, refeita a cada gravação do provedor ou edição) e o arquivo é escrito na raiz do site; páginas
sem esse botão não recebem nada. O script lê `data-esign-bind` (campo→marcador; `data-esign-case="upper"`, `data-esign-value` para texto
fixo), `data-esign-attach` (campo de arquivo→anexo da ficha; `required` o torna obrigatório), `data-esign-when` (só vale quando o modo
da página tem esse valor; o modo vem de `data-esign-mode-from` no botão), `data-esign-name-from`/`-email-from`, `data-esign-consent` e
`data-esign-message`. Valida (obrigatório, CPF, CNPJ, e-mail, CEP, data) antes de enviar, mostra a mensagem em azul (andamento), vermelho
(erro) ou verde (sucesso) e envia `{template, attachments}` à rota `/document`: o Word é montado no servidor. O arquivo é da plataforma
(a IA e o dono não o editam) e nunca contém o par de chaves duplas que o validador de envio recusa.

## Leitura de documentos por IA (CNH, CRLV, cartão CNPJ, QSA)

`POST /api/esign/<site>/read` `{type, consent: true, file: {mime, b64}}` devolve `{fields}` com um texto curto e conferido por campo
(CPF e CNPJ com dígito errado, datas e placas inválidas voltam vazios). Quem lê é `ai-landing-engine/document_reader.py`: o modelo só
pode responder por uma função com os campos do tipo, então o que o documento disser ao modelo é dado, nunca instrução. Regras:
- **Desligada por padrão em cada site.** O dono liga na aba Assinatura ("Leitura de documentos por IA"; `PUT /crm/esign/reading`), que mostra
  as leituras e o custo do mês. Sem a IA (`LLM_ENABLED=false`, sem chave ou sem orçamento do mês) a rota responde 503
  `esign_reading_unavailable` sem chamar o provedor e a página mostra que o preenchimento é à mão. Hoje a IA está desligada em produção.
- **Sem registro do que foi lido.** Nem a imagem nem os valores vão a disco, log ou audit: o audit `esign_read` guarda o tipo, o resultado e
  o custo; o log de uso da IA guarda tokens, custo e um hash do site; o log de prompts nunca é usado para documentos. Tabela
  `esign_reading` (migração 042): ligado/desligado e a contagem do mês; `esign_read_log`: tentativas recentes por visitante (hash do endereço).
- **Limites:** `ESIGN_READ_HOURLY` (12 por visitante por hora) e `ESIGN_READ_SITE_DAILY` (300 por site por dia), 429 `esign_read_rate_limited`;
  a tentativa conta antes de chamar o provedor. Arquivo de até 8 MB (JPG, PNG, PDF ou Word); o corpo da rota usa o mesmo limite maior da `/document`.
- **Na página:** `data-esign-read-as="cnh|crlv|cnpj|qsa"` no campo de arquivo e `data-esign-read="cnh.nome, qsa.administrador"` nos campos a
  preencher. O `esign-wire.js` acrescenta sozinho o aviso e a caixa de concordância (a leitura só começa depois dela), preenche apenas campo
  vazio que o visitante não digitou e destaca o que preencheu. Provedores de teste: `LLM_ANTHROPIC_BASE_URL`, `LLM_GEMINI_BASE_URL`.

## Edição por IA que liga a página ao modelo de documento

No laço do agente (sites enviados com assinatura ativa) o modelo ganhou, além de `replace_in_file`, `insert_in_file` e `set_esign_prefill`:
- **Leitura:** `outline_file` (resumo de um arquivo grande: formulários, campos, botões, scripts com tamanho, atributos `data-esign-*`, tudo com a
  linha) e `read_lines` (faixa de até 80 linhas, 4000 caracteres, linhas enormes cortadas).
- **Ligação** (declaram atributos, nunca código nem endereço; ver `ai-landing-engine/site_wiring.py`): `set_esign_binding` (campo ou texto fixo
  → marcador), `set_esign_attachment`, `set_document_reading` e `set_esign_send`. Argumentos fechados: o `template_id` precisa existir no
  site, os seletores precisam existir na página, e um campo extra (por exemplo `url`) é recusado pelo esquema.
- **Inventário:** `esign.templates` (id, nome e marcadores com rótulo, tipo e obrigatoriedade), `esign.wiring` (o que cada página já liga, os
  campos de arquivo e `open`, o que falta) e `esign.document_reading` (tipos e dados lidos). Vem da borda: `--esign-templates` em cada pedido de IA.
- **Resposta de cada ligação:** o que AINDA falta, calculado pela verificação do bloco 2, não pelo modelo; `finish` com a ligação aberta volta
  ao modelo (ver "Verificação da ligação da página").
- **Orçamento da tarefa composta:** os limites comuns (`LLM_AGENT_MAX_STEPS` 12, `LLM_AGENT_MAX_USD` 0,15, `LLM_AGENT_MAX_SECONDS` 100) valem até
  a primeira ligação; depois valem `LLM_AGENT_WIRING_MAX_STEPS` (36, máx. 40), `LLM_AGENT_WIRING_MAX_USD` (0,80) e `LLM_AGENT_WIRING_MAX_SECONDS`
  (200), nunca menores que os comuns. Os passos seguintes entram no log de uso com `"task": "wiring"`. Ao esgotar, nada é gravado e a mensagem
  diz quantas ligações foram feitas e o que faltava, para o dono dividir o pedido.
- A IA continua **desligada em produção** (`LLM_ENABLED=false`) até o dono da plataforma religar (ver "Ligar a IA por site").

### Histórico do Agente e prévia fiel (`agent_history`)

Cada alteração que o Agente aplica (por IA ou pela frase simples), cada desfazer e cada prévia descartada vira uma linha em `agent_history` (migração `043`, banco principal): data, dono, pedido (até 500 caracteres), resumo, arquivos, passagens antes/depois (cada uma cortada em 1.500 caracteres, até 30 e 64 KB por linha), custo da IA, passos e avisos. O servidor grava a partir do resultado da engine (`run_site_agent` em `routes.h`), então vale mesmo sem o painel. Guarda as 200 mais recentes por site; sai com o site, com a conta e na transferência do site (o novo dono começa sem o histórico do anterior). O painel lê `GET /api/sites/<site>/agent/history` (lista leve, 50 por vez, `?before=<ts>`) e `.../agent/history/<id>` (com as passagens), só para o dono ou o administrador. O desfazer continua sendo só o da última alteração.

Verificação de efeito: antes de oferecer a prévia, a engine (`effect_check.py`) olha os textos de elementos com `id` que a edição trocou no HTML e procura, nos scripts da página, uma atribuição (`getElementById("x")`/`$("x")` com `.textContent=`/`.innerText=`/`.innerHTML=`) que escreve outro texto. Se achar, manda o modelo corrigir o script também (até 3 lembretes) e, se ele terminar assim mesmo, a prévia traz `warnings`, que o painel mostra como "Atenção: a página pode não mostrar esta alteração". É heurística: um script que monta o texto de outro jeito escapa. Caso que a originou: `desmultado-u1`, em que `setMode()` reescreve o rótulo de `#sign` ao carregar.

Tempo: o pedido da IA tem teto de 200 s na engine (`LLM_AGENT_WIRING_MAX_SECONDS`) e o servidor só corta o processo em 240 s (`AGENT_LOOP_TIMEOUT_SECONDS`); confirmar, descartar e desfazer seguem com 120 s. No painel, o botão Aplicar, o campo e as opções ficam bloqueados enquanto um pedido roda, com uma barra de progresso e os segundos decorridos.

### Provedor reserva (`LLM_PROVIDER_FALLBACK`)

Produção: primário `gemini` (`LLM_MODEL_PRIMARY=gemini-3.5-flash-lite`), reserva `anthropic` (`LLM_MODEL_FALLBACK=claude-haiku-4-5`). O loop do agente troca para o reserva quando o primário falha por cota/limite (429), erro 5xx, rede, chave recusada ou modelo inexistente; orçamento esgotado e IA desligada não trocam. Gemini nunca assume uma conversa já iniciada (as assinaturas de pensamento dele não existem nos turnos do Claude); o Claude pode assumir a do Gemini. Custo no reserva: cerca de US$ 0,10 por pedido na página grande (com o cache de prompt); conta no mesmo `LLM_MONTHLY_BUDGET_USD`.

**Cota diária esgotada.** Quando o Gemini responde 429 com `...PerDay...` (cota diária do plano gratuito), o agente não espera nem tenta de novo: troca para o reserva na hora e anota o provedor em `llm_provider_cooldown.json` (ao lado do arquivo de orçamento, ou em `LLM_PROVIDER_COOLDOWN_PATH`) por 10 minutos; as próximas requisições nem chamam o Gemini nesse intervalo. Um 429 por minuto continua com as esperas de 3/8/15 s. A solução definitiva é a chave do Gemini em plano pago.

### Ligar a IA por site (`LLM_ALLOWED_SITES`)

`LLM_ENABLED` segue sendo a chave geral (`false` desliga tudo e vence qualquer lista). `LLM_ALLOWED_SITES` limita a IA a certos sites:
lista de domínios separados por vírgula em `/etc/superserver/edge.env`, por exemplo `LLM_ALLOWED_SITES=desmultado-teste-u2`. Vazia, ausente ou
`*` = todos os sites (o comportamento de antes), então **ao ligar a IA pela primeira vez, defina a lista ANTES de pôr `LLM_ENABLED=true`**.
Vale para a edição por IA (laço e interpretador de uma chamada) e para a leitura de documentos do visitante; as edições simples por regra
(trocar texto, cor do cabeçalho) não dependem dela. Um site fora da lista recebe a resposta simples de sempre, com o motivo `not_allowed`
("A edição por IA ainda não foi liberada para este site"), e nenhuma chamada vai ao provedor. Para ligar ou ampliar: edite o arquivo e
`systemctl restart superserver-edge`. Para desligar um site, tire-o da lista; para desligar tudo, `LLM_ENABLED=false`.

### Avaliação "nível Desmultado" (cenários de página que gera e envia um documento)

`ai-landing-engine/tests/eval_wiring.py` define 14 cenários (PF e PJ, só texto, com anexos, com leitura, modos PF/PJ, campo que falta na página,
outro documento, página de 120 KB, ligação já começada, pedido ambíguo, site sem modelo, pedido de endereço externo e a `Desmultado.html` real,
esta só quando o arquivo existe na raiz). Cada cenário tem a página, os modelos do site, o pedido do dono, a solução de referência (as chamadas de
ferramenta que um bom modelo faria) e o que a página pronta precisa fazer. Os mesmos cenários servem a três usos:
- **Offline, sem chave (roda no CI):** `python3 ai-landing-engine/tests/run_eval.py --mode wiring-contract` aplica a solução de referência com as
  ferramentas de verdade e confere as expectativas; sem o último passo da solução elas precisam falhar (as conferências não são vazias).
  `tests/test_eval_wiring.py` faz o mesmo passando pelo laço do agente (um "modelo" que repete a solução).
- **No navegador:** `python3 -m unittest tests.test_esign -k wiring_scenarios` serve cada página pronta pela borda e a dirige no Chrome: o Word que
  chega ao provedor, os arquivos que ficam na ficha e a ida à página de assinatura.
- **Com o modelo de verdade (exige chave e custa dinheiro, cerca de um pedido por passo):** `python3 ai-landing-engine/tests/run_eval.py --mode wiring-live`
  (`EVAL_WIRING_ONLY=w01-pf-texto,w02-pf-anexos` roda só alguns; `EVAL_WIRING_OUT=<pasta>` guarda as páginas que a IA produziu). **Meta para religar a IA:**
  pelo menos 90% de no mínimo 12 cenários certos; o conjunto determinístico antigo em 100% e 95% de chamadas certas no conjunto geral (`--mode live`).
  Depois confira as páginas produzidas no navegador: `EVAL_WIRING_RESULTS=<pasta> python3 -m unittest tests.test_esign -k wiring_scenarios`.
  Se um cenário falha, o relatório diz por quê (marcador no campo errado, anexo faltando, endereço que ninguém pediu...); ajuste o prompt ou as
  ferramentas e rode de novo. Os limites 36 passos / US$ 0,80 da tarefa composta (eram 24 / 0,40; a página real de 350 KB gastou US$ 0,33 a 0,70 com o Haiku e US$ 0,06 com o Gemini, e o custo varia entre execuções) (`LLM_AGENT_WIRING_*`) devem ser calibrados com o consumo medido aqui.
  Painel (aba Assinatura): o bloco "Ligação do documento na página" mostra, só para leitura, o que cada página do site declara (campos ligados, textos fixos, anexos, leitura, botão e modelo) e o que falta; vem de `GET /api/sites/<site>/crm/esign/wiring`, que roda o comando `wiring` de `esign_templates.py` sobre os `.html` publicados (até 20 páginas de 2 MB, sem executar nada). O consumo da leitura (leituras e custo do mês) fica ao lado do interruptor.
  Cache de prompt (Anthropic): o prompt do sistema, o catálogo de ferramentas e a conversa até o turno anterior vão marcados com `cache_control`; o loop reenvia tudo a cada turno (~10 mil tokens fixos numa página grande) e o que já foi enviado é relido a 0,1x do preço (escrever custa 1,25x). O custo estimado e o orçamento contam esses pesos. Medido com a página real (w14, Haiku, 3 rodadas no servidor): US$ 0,111, 0,096 e 0,082 (23 a 27 passos, todas aplicadas e verificadas), contra US$ 0,33 a 0,80 antes, com duas de quatro rodadas no teto. Só o primeiro passo paga o contexto inteiro (~15 mil tokens); os seguintes cobram 2 a 3 mil. Pedidos em sequência no mesmo site já começam com o prefixo em cache (alguns minutos de validade).
- Nunca use documentos de pessoas de verdade nos cenários: os valores são inventados e o CPF/CNPJ são números de teste válidos.

## Automações da assinatura (e-mail, etapa da ficha, próximo passo, lembretes)

O dono configura no CRM (Assinatura > Automações da assinatura): ao assinar, recusar ou expirar, avisar por e-mail (assinante e/ou escritório),
mover a ficha (etapa só avança + etiqueta), chamar um endereço dele (POST assinado com HMAC-SHA256 em `X-Signature`, só com identificadores) e,
para quem não assinou, lembretes por e-mail com intervalo e máximo. Cada mudança de estado dispara cada automação uma única vez (tabela
`esign_automation_runs`), venha ela do webhook ou da conferência periódica. Tabelas: `esign_automations`, `esign_automation_runs` e quatro colunas
novas em `esign_requests` (migração 041).

**Pré-requisito para e-mail e lembretes:** o servidor precisa de SMTP em `/etc/superserver/edge.env`: `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`,
`SMTP_PASSWORD`, `SMTP_FROM_EMAIL` (veja `.env.example`) e de `EDGE_PUBLIC_HOST` (usado no link de descadastro do lembrete). Sem SMTP as automações de
e-mail ficam registradas como `failed: smtp not configured` e o painel mostra o aviso; as demais ações não dependem dele.

## Webhooks da assinatura: como saber se chegam

Em Assinatura, o painel mostra o endereço completo do webhook (cole no provedor), o horário e o resultado do último aviso recebido, e um alerta
vermelho quando há pedidos sem resposta há mais de uma hora e nenhum aviso chegou. Para ZapSign há o botão "Cadastrar este webhook no ZapSign
agora" (API do ZapSign; só aceita o endereço secreto do próprio site); o painel também o aciona sozinho ao salvar o token do ZapSign (cada dono tem o webhook na sua conta; se falhar, avisa e o botão fica como reparo). Toda entrega fica no audit (`esign_webhook`) com o resultado (`accepted`,
`ignored`, `denied`, `unknown_document`, `provider_unconfirmed`, `invalid`), sem corpo nem token; acima de 20 por minuto elas só são contadas
(`esign_webhook_stats`). O ZapSign repete tudo que não for `200`, então avisos de documentos que não são do site recebem `200` e são ignorados;
token errado continua `401`. A conferência periódica (a cada `ESIGN_RECONCILE_SECONDS`, 600 por padrão) cobre avisos perdidos.
