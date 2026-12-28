## ADDED Requirements

### Requirement: Signature Endpoint in the Inventory
Para sites enviados com assinatura ativa, o inventário enviado à IA SHALL trazer o caminho do endereço de assinatura do site (`/api/esign/<domínio>/document`) e SHALL indicar se a página já o usa.

#### Scenario: Endpoint known to the AI
- **WHEN** a assinatura está ativa e a página tem `WEBHOOK_URL=""`
- **THEN** o inventário traz o caminho do endereço, para a IA apontar o `WEBHOOK_URL` para ele

### Requirement: Clear Answer About the Trigger Marker
Quando o pedido for fazer um botão "direcionar para a assinatura no provedor" e o botão já tiver `data-esign-trigger`, a IA SHALL explicar que o marcador só abre o formulário da plataforma e que o envio do documento da página depende do endereço de assinatura, em vez de responder que o botão já está configurado.

#### Scenario: Marker already there
- **WHEN** o botão já tem `data-esign-trigger` e a página envia o documento por `WEBHOOK_URL` vazio
- **THEN** a IA aponta o `WEBHOOK_URL` para o endereço de assinatura do site, ou explica o que falta, e nunca responde só que o atributo já existe
