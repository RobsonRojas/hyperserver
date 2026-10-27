# Tasks: add-growth-features

## 1. Formulários e leads

- [x] 1.1 Migrações: `form_config`, `leads` (consentimento, origem, status, retenção), `email_outbox` e índice por site/data
- [x] 1.2 Renderizar formulário acessível quando habilitado, com labels, consentimento, honeypot e token de tempo assinado
- [x] 1.3 Implementar `POST /forms/<host>` com resolução de site, validação server-side, limite de corpo/content-type e erros por campo
- [ ] 1.4 Aplicar rate limit global por IP+site e por site, tempo mínimo de preenchimento e quarentena de spam
- [x] 1.5 Gravar lead + outbox de notificação na mesma transação e implementar worker com retry/backoff
- [ ] 1.6 Implementar lista, filtro, detalhe, exclusão e exportação CSV de leads com escopo de dono
- [ ] 1.7 Implementar expurgo por retenção e garantir ausência de PII em access/error logs
- [ ] 1.8 Testes: submissão válida, erros por campo, honeypot, rate limit, site suspenso, falha de e-mail sem perder lead e retenção

## 2. Analytics

- [ ] 2.1 Emitir evento de analytics para GET HTML 200/304 com host, caminho, classe de referrer e de dispositivo, sem persistir IP
- [ ] 2.2 Implementar hash de IP com salt diário em memória compartilhada e rotação/descarte do salt
- [ ] 2.3 Implementar agregador diário com filtro de bots, deduplicação e expurgo de eventos brutos em 48 h
- [ ] 2.4 Criar tabela `analytics_daily` e consultas por site/período com paginação
- [ ] 2.5 Implementar relatório no dashboard (visitas, top páginas, referrers, dispositivos) e exportação
- [ ] 2.6 Testes: contagem sem cookies, salt muda entre dias, bots excluídos, nenhum perfil individual e escopo por site

## 3. SEO técnico

- [x] 3.1 Gerar `sitemap.xml` com home, catálogo e itens, usando domínio canônico verificado ou subdomínio da plataforma
- [x] 3.2 Gerar `robots.txt` padrão (allow público, disallow admin, referência ao sitemap) preservando customização do dono
- [x] 3.3 Adicionar canonical, meta description, Open Graph, Twitter Cards e JSON-LD por template
- [ ] 3.4 Implementar token de verificação do Search Console (meta/arquivo) e status no painel
- [ ] 3.5 Disparar re-render quando um domínio for verificado/revogado para atualizar canonical e sitemap
- [x] 3.6 Testes: sitemap sem URLs quebradas, remoção de item sai do sitemap, robots preservado, metadata válida e verificação servida

## 4. Configuração, privacidade e validação

- [ ] 4.1 Telas de configuração de formulário e SEO por site com validação
- [ ] 4.2 Documentar finalidade/base legal e retenção de leads e analytics na política de privacidade
- [ ] 4.3 Adicionar flags `LEAD_FORMS_ENABLED`, `ANALYTICS_ENABLED`, `SEO_GENERATION_ENABLED` e documentar rollback
- [ ] 4.4 Rodar suíte completa e validar E2E de formulário→lead→notificação→exportação e de geração de SEO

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

