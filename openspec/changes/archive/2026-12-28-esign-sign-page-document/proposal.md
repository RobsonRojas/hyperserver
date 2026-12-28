## Why

No Desmultado (`desmultado-teste-u2`) o botão "Assinar procuração" valida a ficha, monta a procuração em Word no navegador e faz `POST` em `WEBHOOK_URL` com `{tipo, dados, procuracao_docx_base64}`, esperando `{sign_url}` de volta. Com o link, a página mostra "Assinar agora". Hoje `WEBHOOK_URL` é vazio, e a página cai no modo de teste ("Tudo certo! Modo de teste: nada foi enviado de verdade"). Os dados nunca chegam a um provedor.

A plataforma só sabe assinar o documento **fixo** que o dono cadastra (`GET /api/esign/<domínio>/token` e `POST …/request`). Ela não aceita um documento produzido pela página. O marcador `data-esign-trigger` só abre o formulário da plataforma, que assina esse documento fixo. Foi isso que gerou a confusão ("já possui o atributo", e nada acontece).

## What Changes

- **Endereço público novo**: `POST /api/esign/<domínio>/document`. Recebe o documento (Word ou PDF) e o signatário vindos da página, cria o pedido no provedor configurado com **esse** documento e responde `{sign_url, state}` (ou os dados do embed, quando o provedor não tem link). O contrato é o que o Desmultado já espera.
- **Proteções**: mesma origem do site, limite por IP, limite por hora por site (o mesmo teto dos pedidos atuais), tamanho máximo, tipo conferido pelos primeiros bytes, consentimento obrigatório. Um token de uso único, se enviado, é validado como hoje.
- **Privacidade**: ao provedor vão só o documento e o nome e e-mail do signatário. O campo `dados` (CNH, veículo, endereço) **nunca** é repassado. Ele fica no CRM do site, cifrado, junto do pedido.
- **Provedores**: começa pelo ZapSign. O PDF funciona em todos os provedores que já recebem PDF; o Word depende de o provedor aceitá-lo (a verificar no sandbox do ZapSign). Onde não for aceito, a resposta é um erro claro, e não uma falha obscura. O gov.br manual fica de fora, porque o seu fluxo baixa o documento fixo.
- **Agente de IA**: passa a saber o endereço do site (no inventário) e a explicar que `data-esign-trigger` só abre o formulário da plataforma e que o envio da procuração depende desse endereço. Em vez de responder "o botão já possui o atributo", ele pode apontar o `WEBHOOK_URL` para o endereço (uma troca de texto que ele já faz).
- O fluxo do documento fixo e o botão `data-esign-trigger` continuam como estão.

## Capabilities

### Modified Capabilities
- `e-signature-button`: endereço público para assinar o documento da página.
- `e-signature-providers`: documento recebido por pedido, tipos aceitos por provedor e dados que nunca saem para o provedor.
- `ai-site-customizer`: endereço de assinatura no inventário e mensagem mais útil.

## Impact

`edge-host/src/esign_routes.h` (rota, validação, limites) e `esign.h` (tipo do documento no ZapSign), `ai-landing-engine/llm_adapter.py` e `site_fields.py` (inventário e prompt), testes de ponta a ponta com o ZapSign simulado, teste de navegador com a página real do Desmultado e a validação no sandbox real do ZapSign. A página do site de teste só muda por pedido seu à IA (apontar `WEBHOOK_URL` e acrescentar o signatário); este projeto não a altera.
