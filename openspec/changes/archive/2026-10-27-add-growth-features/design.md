# Design: add-growth-features

## Context

O edge serve HTML estático e já grava access log JSON; a engine renderiza páginas e itens; existe e-mail transacional (`transactional-email`, `mailer.py`) e a captura de formulário seria o primeiro endpoint público de escrita por site. Não há analytics, sitemap, meta social nem verificação de Search Console. Ver `proposal.md` para a motivação (O7/O8).

## Goals / Non-Goals

**Goals:**
- Transformar visita em lead com baixo atrito e sem expor PII em logs.
- Dar ao dono do site visibilidade agregada e pronta para SEO.
- Manter o modelo estático: nada de JavaScript de terceiros nem cookies de rastreamento.
- Reutilizar o e-mail transacional e o rate limit global.

**Non-Goals:**
- CRM completo (pipeline, tarefas, automação de nutrição).
- Analytics de jornada entre sites ou atribuição multi-touch.
- A/B testing e personalização em tempo real.
- E-commerce/checkout nos sites.
- Captcha de terceiros por padrão (só opcional).

## Decisions

### D1 — Endpoint de formulário no edge com configuração por site
`POST /forms/<host>` resolve o site pelo `Host`, carrega `form_config` (campos, obrigatoriedade, texto de consentimento, destino, retenção) e valida no servidor. A página renderizada inclui um token de tempo assinado (`HMAC(site_secret, ts|path)`) em campo oculto, um honeypot e um campo de consentimento. O endpoint aplica limite de corpo, content-type, rate limit global por IP+site e por site, sanitiza a entrada e grava o lead. Respostas não ecoam dados e não revelam existência de site suspenso.
- *Alternativas:* (a) serviço de formulário de terceiro (Formspree etc.) — sem controle de LGPD, retenção e marca; (b) endpoint genérico sem token — abre spam trivial; (c) validar no browser — insuficiente.
- O token de tempo é HMAC com segredo por site e janela (mín. 2 s, máx. 2 h), o que barra bots que postam direto no endpoint sem carregar a página.

### D2 — Notificação assíncrona via outbox de e-mail
O aceite do lead grava em `leads` e em `email_outbox` na mesma transação; um worker supervisionado envia pelo `mailer.py` com retry/backoff e marca o resultado. Falha de e-mail não perde o lead; nenhum conteúdo do lead vai para logs. O destino é validado na configuração do site.
- *Alternativas:* (a) `popen()` síncrono no request — bloqueia worker e perde o lead em timeout; (b) envio direto pelo edge — duplica o cliente SMTP; (c) sem notificação — quebra a proposta de valor.

### D3 — Analytics server-side com hash diário de IP
O edge emite um evento de analytics apenas para `GET` de página HTML de site com status `200` (inclui `304`), contendo host, caminho, classe de referrer e classe de dispositivo, além do hash do IP com salt diário mantido em memória compartilhada. O salt é rotacionado à meia-noite UTC (nova leitura via `SIGHUP`/timer) e o anterior é descartado após 48 h; o IP bruto nunca é persistido. Um job diário agrega em `analytics_daily` (site, data, caminho, classe de referrer, classe de dispositivo, views), aplica filtro de bots por UA e apaga eventos brutos após 48 h.
- *Alternativas:* (a) beacon JS — adiciona dependência no site e é bloqueado por adblock; (b) Google Analytics — cookies/terceiros e LGPD; (c) guardar IP bruto e anonimizar depois — exposição desnecessária.
- Deduplicação: hash(salt_diário + IP) + caminho + dia; refresh/prefetch conta como view, documentado. Admin/API/assets e hosts desconhecidos não entram.

### D4 — SEO gerado no render, com domínio canônico definido
`site_render.py` passa a gerar `sitemap.xml` (home, catálogo, cada item), `robots.txt` (allow público, disallow `/admin`, referência ao sitemap), canonical por página, `meta description`, Open Graph/Twitter Cards e JSON-LD conforme o template (`LocalBusiness`, `RealEstateListing`, `Service`). O domínio canônico é o domínio customizado verificado quando existir, senão o subdomínio da plataforma. `robots.txt` customizado do dono é preservado. A verificação de Search Console é emitida como meta tag ou arquivo, a partir do token salvo na configuração.
- *Alternativas:* (a) gerar SEO no edge por request — quebra o modelo estático; (b) só meta tags manuais — não escala; (c) sitemap global da plataforma — irrelevante para o cliente.
- A verificação de domínio (`harden-edge-security-p0`) dispara re-render para atualizar canonical/sitemap.

### D5 — Dashboard de leads e analytics
Telas por site: lista de leads com filtro por período/status, detalhe, exclusão e exportação CSV; relatório de analytics com visitas, top páginas, referrers e dispositivos; configuração de formulário e SEO. Todas as consultas são escopadas ao dono e paginadas.

### D6 — Privacidade e retenção
Leads guardam consentimento (texto/versão), página de origem, timestamp e status; retenção configurável por site com job de expurgo; exportação/exclusão pelo controlador (dono). Analytics é agregado e não identifica visitantes; a política de privacidade documenta a finalidade e a base legal. Access log não registra corpo nem query string de submissão.

## Risks / Trade-offs

- [Spam sofisticado burla honeypot/token] → camadas (token, tempo mínimo, rate limit, heurística) e quarentena revisável; captcha opcional por site.
- [Analytics subconta visitas cacheadas/304] → contar requisições condicionais como view e documentar a limitação.
- [Filtro de bots gera falso positivo/negativo] → heurística versionada e possibilidade de reprocessar eventos dentro da janela de 48 h.
- [E-mail de notificação cai em spam] → SPF/DKIM/DMARC do domínio remetente (já documentado) e fallback visível no painel.
- [Sitemap desatualizado após mudança de domínio] → re-render no evento de verificação e job diário de consistência.
- [PII em logs por engano] → testes explícitos de ausência de e-mail/telefone/mensagem no access log e no log de erro.
- [Retenção de leads vs. obrigação legal] → prazo configurável com piso e registro de exclusão.

## Migration Plan

1. Migrações aditivas: `form_config`, `leads`, `email_outbox`, `analytics_daily`, `analytics_salt` e configuração de SEO por site.
2. Publicar endpoint de formulário desabilitado por site; habilitar em sites piloto.
3. Ativar coleta de analytics em modo somente agregado e validar com tráfego sintético.
4. Liberar geração de SEO no próximo re-render; re-render em massa controlado.
5. Liberar dashboard e exportação.
- **Rollback:** flags `LEAD_FORMS_ENABLED`, `ANALYTICS_ENABLED`, `SEO_GENERATION_ENABLED`; dados coletados permanecem consultáveis ou são expurgados conforme retenção.
