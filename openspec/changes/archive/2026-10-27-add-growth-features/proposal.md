# Proposal: add-growth-features

## Why

O cliente final não paga pelo site em si: paga por leads e visibilidade. Hoje a plataforma entrega páginas estáticas bonitas, mas não captura contato (O8) nem mede/otimiza presença (O7), e o próprio site não tem sitemap, meta social ou verificação de Search Console. Sem formulários e analytics, o valor entregue é difícil de provar e a retenção fica frágil — é o item P2 de maior impacto direto no cliente.

## What Changes

- **Formulários que viram leads**: formulário por site/template, endpoint de submissão com validação server-side, proteção contra spam (honeypot, rate limit por IP/site, pontuação mínima), armazenamento do lead, notificação por e-mail transacional e exportação CSV.
- **Consentimento e retenção de leads**: registro de consentimento (LGPD) junto ao lead, retenção configurável por site e exclusão a pedido; PII nunca vai para o access log.
- **Analytics privacy-friendly**: contagem de page views sem cookies, com hash diário salgado de IP, por site/página/referrer/dispositivo; agregação diária e painel no dashboard, sem rastrear visitantes entre sites.
- **SEO técnico embutido**: `sitemap.xml` e `robots.txt` por site, canonical, Open Graph/Twitter Cards, JSON-LD, meta description e arquivo/meta de verificação do Search Console, gerados no re-render.
- **Indicadores no dashboard**: visitas, leads e páginas mais vistas por período, com exportação.
- **BREAKING (menor)**: sites que já tinham `robots.txt` customizado passam a preservá-lo; o gerado é o default.

## Capabilities

### New Capabilities

- `lead-capture`: formulários por site, endpoint de submissão, anti-spam, armazenamento, notificação, exportação e retenção de leads com consentimento.
- `site-analytics-seo`: analytics agregado sem cookies, sitemap/robots, metadados sociais/estruturados e verificação de Search Console por site.

### Modified Capabilities

- `site-rendering`: o re-render passa a gerar também artefatos de SEO (`sitemap.xml`, `robots.txt`, meta tags) e a página de formulário configurada.

## Impact

- **Engine**: geração de página de contato/formulário, `sitemap.xml`, `robots.txt` e meta tags no template; endpoint de submissão servido pelo edge.
- **Edge**: rota `POST /forms/<site>` com validação, rate limit, CORS/CSRF e limite de payload; registro de evento de analytics sem PII.
- **Banco**: tabelas de leads, consentimento, configuração de formulário e agregados diários de analytics.
- **UI**: painel de leads (lista, filtro, exportação), configuração de formulário e relatório de analytics/SEO.
- **Dependências**: e-mail transacional (já previsto em `transactional-email`) para notificar novos leads.
- **Conformidade**: base legal e retenção documentadas por finalidade; exportação/exclusão de lead pelo controlador (dono do site).
