# Tasks: add-growth-features

## 1. Formulários e leads

- [ ] 1.1 Migrações: `form_config`, `leads` (consentimento, origem, status, retenção), `email_outbox` e índice por site/data
- [ ] 1.2 Renderizar formulário acessível quando habilitado, com labels, consentimento, honeypot e token de tempo assinado
- [ ] 1.3 Implementar `POST /forms/<host>` com resolução de site, validação server-side, limite de corpo/content-type e erros por campo
- [ ] 1.4 Aplicar rate limit global por IP+site e por site, tempo mínimo de preenchimento e quarentena de spam
- [ ] 1.5 Gravar lead + outbox de notificação na mesma transação e implementar worker com retry/backoff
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

