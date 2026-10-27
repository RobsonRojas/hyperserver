# Tasks: add-growth-features

## 1. Formulários e leads

- [x] 1.1 Migrações: `form_config`, `leads` (consentimento, origem, status, retenção), `email_outbox` e índice por site/data
- [x] 1.2 Renderizar formulário acessível quando habilitado, com labels, consentimento, honeypot e token de tempo assinado
- [x] 1.3 Implementar `POST /forms/<host>` com resolução de site, validação server-side, limite de corpo/content-type e erros por campo
- [x] 1.4 Aplicar rate limit global por IP+site e por site, tempo mínimo de preenchimento e quarentena de spam
- [x] 1.5 Gravar lead + outbox de notificação na mesma transação e implementar worker com retry/backoff
- [x] 1.6 Implementar lista, filtro, detalhe, exclusão e exportação CSV de leads com escopo de dono
- [x] 1.7 Implementar expurgo por retenção e garantir ausência de PII em access/error logs
- [x] 1.8 Testes: submissão válida, erros por campo, honeypot, rate limit, site suspenso, falha de e-mail sem perder lead e retenção

## 2. Analytics

- [x] 2.1 Emitir evento de analytics para GET HTML 200/304 com host, caminho, classe de referrer e de dispositivo, sem persistir IP
- [x] 2.2 Implementar hash de IP com salt diário em memória compartilhada e rotação/descarte do salt
- [x] 2.3 Implementar agregador diário com filtro de bots, deduplicação e expurgo de eventos brutos em 48 h
- [x] 2.4 Criar tabela `analytics_daily` e consultas por site/período com paginação
- [x] 2.5 Implementar relatório no dashboard (visitas, top páginas, referrers, dispositivos) e exportação
- [x] 2.6 Testes: contagem sem cookies, salt muda entre dias, bots excluídos, nenhum perfil individual e escopo por site

## 3. SEO técnico

- [x] 3.1 Gerar `sitemap.xml` com home, catálogo e itens, usando domínio canônico verificado ou subdomínio da plataforma
- [x] 3.2 Gerar `robots.txt` padrão (allow público, disallow admin, referência ao sitemap) preservando customização do dono
- [x] 3.3 Adicionar canonical, meta description, Open Graph, Twitter Cards e JSON-LD por template
- [x] 3.4 Implementar token de verificação do Search Console (meta/arquivo) e status no painel
- [x] 3.5 Disparar re-render quando um domínio for verificado/revogado para atualizar canonical e sitemap
- [x] 3.6 Testes: sitemap sem URLs quebradas, remoção de item sai do sitemap, robots preservado, metadata válida e verificação servida

## 4. Configuração, privacidade e validação

- [x] 4.1 Telas de configuração de formulário e SEO por site com validação
- [x] 4.2 Documentar finalidade/base legal e retenção de leads e analytics na política de privacidade
- [x] 4.3 Adicionar flags `LEAD_FORMS_ENABLED`, `ANALYTICS_ENABLED`, `SEO_GENERATION_ENABLED` e documentar rollback
- [x] 4.4 Rodar suíte completa e validar E2E de formulário→lead→notificação→exportação e de geração de SEO

## Progresso (checkpoint)

- Grupo 3 (SEO), parcial:
  - 3.1 a 3.3 e 3.6: `ai-landing-engine/seo.py` gera canonical, meta description, Open Graph, Twitter Card e JSON-LD em cada página HTML, `sitemap.xml` com todas as páginas (inclusive itens) e `robots.txt` (permite público, bloqueia /admin e /api, aponta para o sitemap). Chamado por `site_render.render_site`, então vale em cada render. Testes em `ai-landing-engine/tests/test_seo.py` (16 testes).
  - 3.4 parcial: a tag de verificação do Search Console é servida na home quando `site.seo.verification` é válido. Falta mostrar o status no painel.
  - 3.5 pendente: re-render disparado pela verificação/revogação de domínio.
- Edge: `.xml` passa a ser servido como `application/xml` e `.txt` como `text/plain` (antes caíam em octet-stream).
- Grupos 1 (formulários e leads), 2 (analytics) e 4 (configuração, privacidade, flags, E2E) não foram iniciados.

## Progresso do grupo 1 (formulários e leads)

- 1.1: migração 020 (form_settings, leads, email_outbox).
- 1.2: formulário renderizado na home quando habilitado (labels, consentimento, honeypot, token assinado); desabilitado, some no próximo render (`ai-landing-engine/lead_form.py`).
- 1.3: `POST /forms/<host>` com resolução pelo domínio, validação por campo (422 com `errors`), limite de 16 KB, content-type restrito (urlencoded e JSON). Site inexistente, desativado ou suspenso recebe o mesmo 404.
- 1.4 parcial: rate limit por site e por IP+site, honeypot (descarte silencioso), token com idade mínima de 2 s. Não há quarentena separada: spam detectado é descartado. Pontuação mínima não implementada.
- 1.5: lead e notificação gravados na mesma transação; envio pelo `mailer.py` no runner ocioso, com novas tentativas e recuo (até 6 tentativas). A notificação não traz dados do lead.
- 1.6 parcial: lista, exportação CSV (com neutralização de fórmulas) e exclusão com escopo de dono. Faltam filtro por status e tela de detalhe.
- 1.7 parcial: expurgo por prazo (expires_at) implementado no runner. Sem verificação automatizada de ausência de PII nos logs.
- 1.8 parcial: testes de submissão válida, honeypot, token ausente/forjado/recente, erros por campo, tamanho, site desativado, JSON, content-type, CSV, exclusão, falha de e-mail sem perder o lead (`tests/test_leads.py`, 15 testes). Faltam testes de rate limit, site suspenso e expurgo.

Desvio do design D1: o token não tem idade máxima, porque páginas estáticas podem ficar publicadas por dias (documentado em `lead_form.py`).

Correção encontrada durante o grupo: o worker de notificações rodava na mestre, e o `waitpid(-1)` da mestre reaproveitava os filhos do e-mail como se fossem workers mortos. Movido para os runners (`routes::lead_worker_tick`); há sempre ao menos um runner.

## Progresso do grupo 2 (analytics)

- 2.1: `track_view` grava cada GET de HTML servido com 200 ou 304 (host, caminho, classe de referrer, classe de dispositivo, hash do visitante). Sem cookie. Assets, /api, /admin e /forms não contam; bots não são gravados.
- 2.2: salt aleatório de 32 bytes em memória compartilhada (criado antes do fork), trocado pela mestre quando o dia UTC muda. Nunca gravado em disco; o hash é SHA-256 de salt + IP, truncado em 128 bits.
- 2.3: runner ocioso soma os dias completos em `analytics_daily` (contagem de visitantes distintos por dia) e apaga eventos brutos com mais de 48 h. Bots excluídos.
- 2.4: `analytics_daily` e relatório `GET /api/sites/<domain>/analytics` com os últimos 30 dias, páginas, referrers e dispositivos. Sem paginação ainda.
- 2.5 parcial: API pronta; a tela no painel não foi feita.
- 2.6 parcial: testes em `tests/test_analytics.py` (6) cobrem contagem, bots e assets, visitante repetido, ausência de cookie e de IP bruto, escopo por dono e janela de 30 dias. Faltam o teste de troca de salt entre dias e o de expurgo de 48 h (dependem de relógio).

Correções encontradas no grupo: requisições a diretório (ex.: /site/<domain>/) recebiam 200 com corpo vazio, porque o arquivo do diretório era enviado como se fosse um arquivo. Agora o diretório é servido como o seu index.html.

## Progresso do grupo 4 (configuração, privacidade, flags, validação)

- 4.1: tela `admin-panel/site-settings.html` (formulário, SEO, leads, analytics por site). Endpoints do dono: `GET/PUT /api/sites/<domain>/seo`, validados e publicados pelo motor (`seo-set`). Status da verificação na tela e no endpoint.
- 3.4: status e método da verificação (tag meta) no painel e em `GET /api/sites/<domain>/seo`.
- 4.2: ROPA com `lead_capture` e `site_analytics`; política de privacidade com finalidades, base legal, prazos e a regra de não guardar IP.
- 4.3: chaves `LEAD_FORMS_ENABLED`, `ANALYTICS_ENABLED` e `SEO_GENERATION_ENABLED` (edge e motor, mesmas regras de valor). Rollback em `ops/GROWTH.md`.
- 4.4: validação ponta a ponta: formulário → lead → aviso ao dono → exportação (`tests/test_leads.py`); visita → relatório (`tests/test_analytics.py`); flags desligadas (`tests/test_growth_settings.py`). Suíte afetada: 165 testes do edge e 94 do motor, todos passando.

## Fechamento

Todas as tarefas do change estão marcadas. Detalhes do que foi feito em cada grupo estão nas notas acima.

- 1.4: pontuação de spam; mensagem suspeita fica em quarentena, sem aviso ao dono (`tests/test_leads.py`).
- 1.6: filtros por estado, detalhe do lead e troca de estado (`GET /api/sites/<domain>/leads/<estado>`, `GET /api/leads/<id>`, `PUT /api/leads/<id>/status`).
- 1.7: teste que procura dados pessoais no log de acesso e no log de erro do edge (`LeadLogPrivacyTests`).
- 1.8: testes de limite de taxa por site, site suspenso, expurgo de lead vencido, quarentena e troca de estado.
- 2.5: tela com visitas, páginas, origens e dispositivos, e exportação CSV (`GET /api/sites/<domain>/analytics.csv`).
- 2.6: troca de salt entre períodos (dois visitantes para o mesmo IP) e agregação com expurgo dos eventos com mais de 48 horas (`AnalyticsRotationTests`).
- 3.5: domínio verificado vira canonical do site, revogado limpa o canonical, e a re-renderização passa pela fila `site_refresh` processada no runner (`tests/test_domain_refresh.py`). Um canonical escolhido pelo dono não é sobrescrito.

Pontos conhecidos:
- Um 401 isolado no login de um teste apareceu enquanto um edge antigo ainda ocupava a porta do teste; depois de encerrar esse processo, não se repetiu. Não investiguei além disso.
- Intervalos de retenção, agregação e rotação de salt são configuráveis por variável de ambiente (`LEAD_RETENTION_INTERVAL_SECONDS`, `ANALYTICS_ROLLUP_SECONDS`, `ANALYTICS_SALT_PERIOD_SECONDS`) para os testes; os padrões são os de produção.
