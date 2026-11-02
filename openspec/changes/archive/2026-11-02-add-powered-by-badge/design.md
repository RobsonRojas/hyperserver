## Context

Sites são gerados por `site_render.py` com SEO aplicado depois (`seo.py`); entitlements vêm de `plan_versions`. Ver proposal.md.

## Goals / Non-Goals

**Goals:** selo discreto, acessível e à prova de falha; controle por plano.
**Non-Goals:** editor de selo personalizado; selo em domínio próprio de planos pagos.

## Decisions

### D1 — Selo é parte do render, decidido pelo dado do site
O edge grava `site.badge = {"show": true, "ref": "<codigo>"}` no JSON do site no momento do render, a partir do plano. O motor só obedece o dado. *Alternativa:* motor consultar o banco — acopla motor e banco.

### D2 — Injeção no rodapé, sem quebrar o layout
Elemento `<a rel="noopener">` dentro de um contêiner `data-platform-badge` no fim do `body`, com estilo isolado. Se o template não tiver rodapé, é anexado antes de `</body>`.

### D3 — Link com UTM e ref
`https://<plataforma>/?ref=CODIGO&utm_source=badge&utm_medium=site`. Sem `ref` quando o programa de indicação está desligado.

## Risks / Trade-offs

- [Dono remove o selo editando o HTML] → o conteúdo é regerado a cada publicação; não há edição direta do HTML.
- [Degradação de SEO por link externo] → usamos `rel="noopener nofollow"`.
- [Planos mudam] → mudança de plano dispara re-render do site.

## Migration Plan

Flag `BADGE_ENABLED=false`; ativar e rodar `rerender-all`. Rollback: desligar e re-renderizar.
