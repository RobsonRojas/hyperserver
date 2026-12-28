# e-signature-providers Specification

## Purpose
Defines how each e-signature provider receives the document of a request and which document types it accepts.

## Requirements

### Requirement: Document per Request
O pedido de assinatura SHALL poder receber o documento a assinar junto da requisição, em vez do documento fixo do site. O nome do documento no provedor SHALL ser limitado a 120 caracteres e não SHALL conter dados além do nome informado. Os dados do pedido que ficam no CRM SHALL ser os mesmos de um pedido comum (estado, provedor, identificador externo), e o PDF assinado SHALL voltar ao registro como nos pedidos atuais.

#### Scenario: Signed copy returns to the record
- **WHEN** o signatário conclui a assinatura de um documento enviado pela página
- **THEN** o PDF assinado e o relatório de evidências (quando o provedor tem) são anexados ao registro, como nos pedidos do documento fixo

### Requirement: Document Types per Provider
Cada provedor SHALL declarar quais tipos de documento recebe. O PDF SHALL ser aceito por todos os provedores que recebem PDF hoje, exceto o gov.br manual. O Word SHALL ser aceito apenas pelos provedores cuja API o recebe, e os demais SHALL responder `422` com `esign_document_type_unsupported`, sem criar nada.

#### Scenario: ZapSign with a PDF
- **WHEN** o pedido traz um PDF e o provedor é o ZapSign
- **THEN** o documento segue em `base64_pdf`

#### Scenario: Provider without Word support
- **WHEN** o pedido traz um Word e o provedor não o aceita
- **THEN** a resposta é `422` com `esign_document_type_unsupported`, e nada é enviado

#### Scenario: gov.br manual
- **WHEN** o provedor é o gov.br manual
- **THEN** a rota responde `409` com `esign_document_type_unsupported`, porque o fluxo manual baixa o documento fixo
