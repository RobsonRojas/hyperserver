## Context

Sites são gerados estáticos; o painel mostra o endereço publicado. Ver proposal.md.

## Goals / Non-Goals

**Goals:** compartilhar em um toque, sem script de terceiros nem rastreador.
**Non-Goals:** integração com a API do WhatsApp Business, envio em massa.

## Decisions

### D1 — Link `wa.me` com texto codificado
`https://wa.me/?text=<mensagem codificada>`; abre o app ou o WhatsApp Web. Texto codificado com `encodeURIComponent`, sem HTML. *Alternativa:* Web Share API — não funciona em desktop; pode complementar depois.

### D2 — Botão no site é opt-in do dono
Chave `site.share.whatsapp` (padrão desligada) para não alterar sites existentes; quando ligada o motor insere um `<a>` estático, sem JavaScript.

### D3 — Mensagem editável no painel
Mensagem padrão em português com o endereço; o dono edita antes de abrir o WhatsApp. O link de indicação só entra se o programa estiver ativo e o dono marcar a opção.

## Risks / Trade-offs

- [Texto muito longo] → limite de caracteres e corte seguro.
- [Link quebrado por caracteres especiais] → sempre codificar.
- [Visual do botão destoa do template] → estilo neutro e discreto, com rótulo acessível.

## Migration Plan

Aditivo; opt-in por site. Rollback: retirar o botão (nenhum dado migrado).
