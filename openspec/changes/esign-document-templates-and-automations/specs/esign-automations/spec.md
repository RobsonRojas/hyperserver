## Purpose

Fazer a assinatura continuar depois do clique: avisar as pessoas certas, mudar a etapa da ficha, disparar o próximo passo e lembrar quem não assinou.

## ADDED Requirements

### Requirement: Automations Triggered by State Changes
A plataforma SHALL executar as automações do site quando um pedido de assinatura **muda** de estado para `signed`, `refused` ou `expired`, qualquer que seja a origem da mudança (webhook do provedor ou conferência periódica). Uma mesma mudança SHALL disparar cada automação uma única vez, mesmo que o webhook e a conferência a vejam. Falha de uma ação SHALL NOT impedir as outras nem a gravação do PDF assinado.

#### Scenario: Signed through the periodic check
- **WHEN** a conferência encontra o pedido assinado
- **THEN** as automações de `signed` rodam uma vez e o webhook que chegar depois não as repete

#### Scenario: One action fails
- **WHEN** o envio de e-mail falha e a mudança de etapa está configurada
- **THEN** a etapa muda, a falha fica no audit e o PDF assinado é guardado

### Requirement: Notify by E-mail
A plataforma SHALL enviar e-mail ao assinante e ao escritório (`notify_email` do site) quando o pedido for assinado ou recusado. A mensagem SHALL conter apenas o nome do documento, o estado e a data. Dados do formulário e o PDF assinado SHALL NOT ir no corpo nem em anexo.

#### Scenario: Signed
- **WHEN** o pedido é assinado
- **THEN** o assinante e o escritório recebem um e-mail com o nome do documento e a data

#### Scenario: No recipient
- **WHEN** o site não tem `notify_email`
- **THEN** só o assinante é avisado e nada falha

### Requirement: Notify by WhatsApp
Quando o dono configurar credenciais de um serviço de WhatsApp, a plataforma SHALL poder enviar a mesma mensagem mínima por esse canal. Sem credenciais o canal SHALL ficar desligado, e a plataforma SHALL NOT enviar mensagens de WhatsApp por conta própria. As credenciais SHALL ficar cifradas e nunca aparecer em resposta, audit ou log.

#### Scenario: Channel not configured
- **WHEN** o dono escolhe WhatsApp sem ter cadastrado credenciais
- **THEN** o painel recusa a configuração e explica o que falta

### Requirement: Move the Record to a Stage
A plataforma SHALL permitir configurar, para cada evento, a mudança da etapa da ficha (`contacted`, `qualified` ou `won`) e/ou uma etiqueta livre, por exemplo `procuracao-assinada`. A mudança SHALL gravar o audit com a etapa anterior e a nova, SHALL só avançar a etapa, e SHALL NOT alterar fichas `lost` ou `archived` nem sobrescrever uma etapa mais avançada escolhida pelo dono.

#### Scenario: Stage changes on signature
- **WHEN** o pedido é assinado e a regra define a etapa `qualified` e a etiqueta `procuracao-assinada`
- **THEN** a ficha passa a essa etapa, recebe a etiqueta e o audit registra a mudança

#### Scenario: Owner already advanced the record
- **WHEN** o dono já moveu a ficha para uma etapa posterior à configurada
- **THEN** a etapa não volta atrás

### Requirement: Next Step Through an Outbound Call
A plataforma SHALL poder chamar um endereço `https` do dono quando o evento ocorrer, com assinatura HMAC no cabeçalho. O corpo SHALL ter só identificadores (site, ficha, pedido, estado, data), sem dados pessoais. A chamada SHALL recusar endereços internos ou que resolvam para redes privadas, não seguir redirecionamentos, ter tempo limite curto e repetir com espera crescente um número limitado de vezes.

#### Scenario: Next step is called
- **WHEN** o pedido é assinado e o site tem um endereço de próximo passo
- **THEN** o endereço recebe o aviso assinado, com os identificadores e sem dados pessoais

#### Scenario: Internal address
- **WHEN** o dono cadastra `https://127.0.0.1/…` ou um nome que resolve para rede privada
- **THEN** o cadastro é recusado

#### Scenario: Receiver is down
- **WHEN** o endereço do dono não responde
- **THEN** a plataforma repete algumas vezes e depois desiste, registrando a falha no audit

### Requirement: Reminders for Unsigned Requests
A plataforma SHALL poder lembrar por e-mail quem não assinou, com intervalo em dias e número máximo de lembretes configurados pelo dono. Os lembretes SHALL parar quando o pedido for assinado, recusado ou cancelado, e cada e-mail SHALL ter um jeito de não receber mais lembretes.

#### Scenario: Reminder sent
- **WHEN** um pedido fica `pending` por mais dias que o intervalo configurado
- **THEN** o assinante recebe um lembrete e o contador do pedido aumenta

#### Scenario: Maximum reached
- **WHEN** o limite de lembretes foi atingido
- **THEN** nenhum outro é enviado

#### Scenario: Signed after a reminder
- **WHEN** o assinante assina depois do lembrete
- **THEN** nenhum outro lembrete é enviado

### Requirement: Automation Settings and History
O dono SHALL poder ligar, desligar e editar as automações do site no painel do CRM, e SHALL ver o histórico de execuções (evento, ação, resultado) de cada pedido. Cada mudança de configuração SHALL ficar no audit.

#### Scenario: Owner reviews what ran
- **WHEN** o dono abre um pedido assinado
- **THEN** vê quais automações rodaram e se cada uma deu certo
