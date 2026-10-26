## Context

O painel é uma página única (`admin-panel/index.html`, Vue 3 via CDN). O roteador é
`route()`, ligado a `hashchange`. Ele quebra o hash em `head` (primeiro segmento) e
`param` (o resto) e decide a view por `head`. A view `create` é ativada apenas com
`head === 'create'`. O link do botão usa `#/sites/create`, cujo `head` é `sites`,
então a view de lista é reexibida. Ver `proposal.md` para o impacto.

## Goals / Non-Goals

**Goals:**
- Fazer o botão "Criar site" e o link da mensagem vazia abrirem o formulário.
- Manter `#/create` funcionando.

**Non-Goals:**
- Não mudar a API, o engine nem a tela de criação em si.
- Não reestruturar o roteador em uma biblioteca de rotas.

## Decisions

**D1 — Tratar `sites/create` no roteador, mantendo o link.** O roteador passa a
decidir pelo caminho completo: se o hash for `sites/create`, abre `create`. Assim o
link já publicado continua válido e a correção fica num único lugar. *Alternativa
descartada:* trocar o link para `#/create`. Funciona, mas deixa o roteador com a
inconsistência e não resolve endereços digitados como `#/sites/create`.

**D2 — Manter `#/create`.** Sem custo e evita quebrar favoritos.

## Risks / Trade-offs

- [Regressão em outras rotas com `sites/...`] → a mudança é aditiva: só o caso
  `sites/create` é novo. Conferir `#/sites` e `#/site/<dominio>` no teste manual.
