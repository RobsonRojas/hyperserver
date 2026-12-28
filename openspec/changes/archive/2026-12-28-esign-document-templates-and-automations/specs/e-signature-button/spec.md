## ADDED Requirements

### Requirement: Visitor Attachments Go to the CRM Record
A rota do documento da página SHALL aceitar anexos do visitante (`attachments`: campo, nome e conteúdo), validar o tipo pelo conteúdo (imagem, PDF ou Word), limitar quantidade e tamanho, respeitar a cota de armazenamento do site e gravá-los cifrados na ficha criada, no mesmo registro dos dados do formulário. Os anexos SHALL NOT ser enviados ao provedor de assinatura. Um anexo recusado SHALL impedir o pedido inteiro, sem deixar ficha pela metade.

#### Scenario: Attachments stored
- **WHEN** a página envia a procuração e dois documentos (CNH e CRLV)
- **THEN** a ficha guarda os dois, cifrados, e o dono os vê e baixa pelo CRM

#### Scenario: Attachment not what it claims
- **WHEN** um anexo com nome `cnh.pdf` não é um PDF
- **THEN** o pedido é recusado e nada é criado, nem na ficha nem no provedor

#### Scenario: Storage limit
- **WHEN** os anexos passam da cota do site
- **THEN** o pedido é recusado com uma mensagem clara

#### Scenario: Visitor leaves before signing
- **WHEN** o visitante fecha a página do provedor sem assinar
- **THEN** a ficha e os anexos continuam no CRM com o pedido `pending`
