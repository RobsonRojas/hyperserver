# transactional-email Specification

## Purpose
Permite que o sistema envie e-mails transacionais (recuperação de senha, avisos operacionais) por um canal confiável, com configuração por ambiente e falhas auditáveis — em vez de logar segredos em stderr.
## Requirements
### Requirement: SMTP-Based Delivery
The system SHALL send transactional e-mails through an SMTP provider configured via environment variables (host, port, credentials, sender). When no SMTP configuration is present, the system SHALL be considered unconfigured for production use.

#### Scenario: E-mail is delivered through configured SMTP
- **WHEN** the system needs to send a transactional e-mail and SMTP is configured
- **THEN** the message is submitted to the configured SMTP server with the configured sender

#### Scenario: Missing SMTP configuration is detected
- **WHEN** the system needs to send a transactional e-mail and no SMTP configuration is present
- **THEN** the send fails with an explicit configuration error and no secret or token content is written to logs

### Requirement: Delivery Failure Is Observable
A failed e-mail send SHALL NOT crash the requesting process path, SHALL NOT expose message content or tokens in logs, and SHALL produce an observable error record (log and/or metric) identifying the recipient and failure reason.

#### Scenario: SMTP outage does not expose the token
- **WHEN** an e-mail send fails because the SMTP server is unreachable
- **THEN** the reset request is answered without leaking the token, and an error record naming the recipient and reason is emitted

#### Scenario: Transient failure is retried
- **WHEN** an SMTP submission fails with a transient error
- **THEN** the system retries a bounded number of times before giving up and recording the failure

### Requirement: Message Content Standards
Transactional e-mails SHALL identify the sending platform and the purpose of the message, SHALL contain no credentials other than the single-use reset link/token intended for the recipient, and SHALL be sent as plain text or simple HTML.

#### Scenario: Reset e-mail content
- **WHEN** a password reset e-mail is composed
- **THEN** it contains the reset link/token intended for that recipient and no other user's data or internal system details

### Requirement: Signature Notices Carry Minimal Content
Os e-mails de assinatura (assinado, recusado, lembrete) SHALL ser enviados pelo mesmo canal SMTP, SHALL conter apenas o nome do documento, o estado, a data e, no lembrete, o link de assinatura, e SHALL registrar no audit o resultado do envio sem gravar o endereço do destinatário em texto claro nos logs.

#### Scenario: Delivery failure is observable
- **WHEN** o servidor de e-mail recusa a mensagem de assinatura
- **THEN** o audit registra a falha e a assinatura não é afetada
