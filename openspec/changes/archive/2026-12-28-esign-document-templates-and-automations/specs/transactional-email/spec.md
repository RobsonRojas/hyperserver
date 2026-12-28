## ADDED Requirements

### Requirement: Signature Notices Carry Minimal Content
Os e-mails de assinatura (assinado, recusado, lembrete) SHALL ser enviados pelo mesmo canal SMTP, SHALL conter apenas o nome do documento, o estado, a data e, no lembrete, o link de assinatura, e SHALL registrar no audit o resultado do envio sem gravar o endereço do destinatário em texto claro nos logs.

#### Scenario: Delivery failure is observable
- **WHEN** o servidor de e-mail recusa a mensagem de assinatura
- **THEN** o audit registra a falha e a assinatura não é afetada
