# Auditoria de responsividade

Gerado por `tests/browser/responsive_check.mjs` (change `audit-responsive-gaps`). Não edite à mão.

- Larguras e orientações: 320, 375, 414, 600, 768, 1024, 1280, 1920, 640 (zoom 200%), paisagem 667x375, paisagem 844x390
- Telas e páginas distintas: 60
- Verificações: 2157, falhas: 0
- Limite: Chrome headless único; não substitui um aparelho real.

## Falhas

Nenhuma.

## Como manter

- Rodar: `ONLY=responsive_check bash tests/browser/run.sh` (o conjunto completo roda sem `ONLY`). `RESPONSIVE_FULL=0` mede só 320, 375, 768 e 1280 px.
- **Nova tela do painel:** acrescente `[nome, "#/rota"]` ao perfil certo em `ROLES` dentro de `tests/browser/responsive_check.mjs`. O teste falha para qualquer rota do roteador que não esteja ali.
- **Novo template ou página:** acrescente a página à lista `pages` do mesmo arquivo.
- **Exceções:** só em `tests/browser/responsive_exceptions.json`, cada uma com `match` (trecho do elemento) e o motivo. Prefira corrigir na origem.
- Páginas de marketing (`/galeria`, `/segmentos`) são geradas pelo edge em `ai-landing-engine/output/.marketing`; depois de mudar `segment_pages.py`, elas só mudam quando o edge as reconstrói.
