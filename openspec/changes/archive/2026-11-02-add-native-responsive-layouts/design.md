## Context

`site_render.page()` monta o HTML com `viewport` correto, mas cada template tem seu próprio `style.css` sem `@media`. O painel usa Tailwind (CDN) em um único `index.html`, com algumas classes `md:`/`lg:` já presentes. As peças injetadas (selo, aviso de cookies, WhatsApp, formulário) têm estilos em linha. Ver proposal.md.

## Goals / Non-Goals

**Goals:**
- Nenhuma rolagem horizontal de 320 px até desktop.
- A responsividade vem da base e dos templates, então todo site novo já nasce adaptável.
- Funciona sem JavaScript nos sites.

**Non-Goals:**
- Redesenho visual dos templates, modo escuro, app nativo ou PWA.
- Imagens responsivas com vários tamanhos (`srcset`) geradas pelo servidor; fica para depois.

## Decisions

### D1 — Base compartilhada mais estilo do template
Um `base.css` do motor (reset leve, variáveis, tipografia fluida com `clamp()`, `img{max-width:100%;height:auto}`, grade utilitária, alvos de toque) é gravado em todo site como `base.css` e carregado antes do `style.css` do template. O template só acrescenta o que é dele. *Alternativa:* repetir as regras em cada template — diverge com o tempo e novos templates esquecem.

### D2 — Mobile-first e pontos de quebra enxutos
Regras base valem para telas estreitas; `@media (min-width: 640px)` e `(min-width: 1024px)` ampliam. Grades usam `repeat(auto-fill, minmax(min(100%, 16rem), 1fr))`, o que reduz o número de pontos de quebra. *Alternativa:* desktop-first com `max-width` — quebra mais fácil em telas pequenas.

### D3 — Menu sem JavaScript
Em telas estreitas o menu fica dentro de um `<details>` ("Menu"); em telas largas ele aparece aberto como lista horizontal por CSS. Funciona por teclado e leitor de tela e não depende do `app.js`. *Alternativa:* botão hambúrguer com JS — falha sem script.

### D4 — Peças injetadas usam classes, não estilo em linha
Selo, aviso, WhatsApp e formulário passam a usar classes da base (`.ss-badge`, `.ss-consent`, `.ss-share`). O aviso de cookies ocupa a largura e reserva espaço no fim do corpo, para não cobrir o conteúdo; botões empilham em telas estreitas.

### D5 — Painel: contêineres que rolam e colapso de grades
Tabelas ficam dentro de um contêiner `overflow-x:auto` com `scope` mantido; onde a leitura exige, as linhas viram cartões abaixo de 640 px. Grades usam `grid-cols-1` por padrão e `md:`/`lg:` para ampliar. A navegação vira menu recolhível. *Alternativa:* reescrever o painel — fora de escopo.

### D6 — Teste por largura como contrato
Um teste de navegador abre cada página representativa (templates, item, páginas de segmento, painel) em 320, 375, 768 e 1280 px e falha se `scrollWidth > innerWidth`, se faltar o `viewport` ou se algum alvo de toque principal tiver menos de 44 px. Um novo template entra na lista e é coberto.

## Risks / Trade-offs

- [Sites já publicados não mudam sozinhos] → `rerender-all` aplica; o dono vê a diferença no próximo render.
- [Estilos do template existente conflitam com a base] → a base usa baixa especificidade e o template sobrescreve; o teste de largura pega regressões.
- [Tabelas largas no painel ainda exigem rolagem] → rolagem fica dentro do contêiner, nunca na página.
- [Tailwind via CDN] → as classes responsivas já fazem parte dele; nenhuma dependência nova.

## Migration Plan

Aditivo: base e classes novas, sem mudar dados. Publicar, rodar `rerender-all`. Rollback: remover `base.css` do render e voltar ao `style.css` anterior; nenhum dado migrado.
