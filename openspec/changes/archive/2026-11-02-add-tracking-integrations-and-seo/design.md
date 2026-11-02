## Context

`seo.py` já injeta canonical, descrição, Open Graph, Twitter Card, JSON-LD, sitemap e robots, com `site.seo` (`verification`, `canonical`, `robots`). `lead_form.py` injeta o formulário e segue o mesmo padrão de configuração gravada no dado do site e re-renderizada de forma atômica. O CSP está em modo `Report-Only`. Ver proposal.md.

## Goals / Non-Goals

**Goals:**
- Colar um ID e funcionar, sem HTML nem JavaScript do dono.
- Nenhum rastreador antes do consentimento.
- Toda página com título e descrição próprios e sob controle do dono.

**Non-Goals:**
- Editor de tags do GTM (isso é feito no próprio GTM), outros pixels (TikTok, LinkedIn), API de conversões do servidor.
- Banner de cookies completo com categorias; aqui há um aviso binário (aceitar/recusar).

## Decisions

### D1 — Só o ID entra, o código é gerado
O dono informa `GTM-` + 6 a 10 caracteres alfanuméricos maiúsculos e o Pixel como 8 a 20 dígitos. O motor monta os snippets oficiais; nada do dono é copiado para o HTML. *Alternativa:* campo livre de HTML — risco de XSS e de quebra do site.

### D2 — Consentimento antes de carregar
O snippet é um carregador pequeno e próprio: lê `localStorage` (`ss_consent`); se for `granted`, injeta os scripts do GTM e do Pixel; senão, mostra o aviso. "Aceitar" grava a escolha e carrega na hora; "Recusar" grava e nunca carrega. O aviso tem texto em português, foco por teclado e fica ancorado ao fim da página. *Alternativa:* carregar sempre e depender do Consent Mode do Google — mais complexo e ainda envia dados antes do aceite.

### D3 — Eventos mínimos
Com consentimento, o Pixel dispara `PageView`; no envio do formulário de contato (já interceptado pelo script do formulário), dispara `Lead` no Pixel e `generate_lead` no `dataLayer`. Sem outros eventos automáticos.

### D4 — Personalização de SEO por página, com fallback
`site.seo.pages` é um mapa `caminho → {title, description, image, noindex}`. A ordem de resolução é: valor da página, depois dado do conteúdo (título do item, subtítulo da home), depois o padrão do site. Limites: título até 70, descrição até 160, imagem `https` obrigatória. Páginas `noindex` recebem `<meta name="robots" content="noindex,follow">` e saem do sitemap.

### D5 — Título único por página
Hoje páginas de itens podem repetir o título do site. O título passa a ser `<Item> — <Site>`; a home usa o título do site. Duplicidades dentro do mesmo site são sinalizadas na tela de SEO.

### D6 — CSP
Quando há ID configurado, o cabeçalho do site passa a permitir `googletagmanager.com`, `google-analytics.com` e `connect.facebook.net`. Enquanto o CSP estiver em `Report-Only`, só registra; ao ser aplicado, a lista já está pronta.

## Risks / Trade-offs

- [Taxa de aceite baixa reduz as medições] → inerente ao consentimento; explicar no painel.
- [ID errado] → validação de formato e pré-visualização do snippet; não há como testar o GTM do dono pela plataforma.
- [Título longo cortado no Google] → contador e limite no painel.
- [Mudança de títulos afeta SEO já indexado] → só se aplica em novos renders; `rerender-all` é uma ação consciente.

## Migration Plan

Aditivo e opt-in por site; sem ID, o HTML não muda (exceto os títulos únicos, que entram no próximo render). Rollback: remover os IDs ou `TRACKING_ENABLED=false`.
