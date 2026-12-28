# esign-document-templates Specification

## Purpose
Permitir que o dono de um site cadastre modelos de documento e de formulário, em vez de editar uma página por documento, e reaproveitar o fluxo de assinatura já validado.

## Requirements

### Requirement: Owner-Managed Document Templates
A plataforma SHALL permitir ao dono do site cadastrar, listar, editar e remover modelos de documento. Cada modelo SHALL ter nome, um arquivo Word com campos `{{CHAVE}}` e a definição dos campos (`key`, `label`, `type`, `required`, máscara opcional, e a que tipo de pessoa se aplica: física, jurídica ou ambas). Somente o dono do site SHALL gerenciar os modelos, e cada alteração SHALL ficar no audit.

#### Scenario: Owner registers a template
- **WHEN** o dono envia um Word com `{{NOME}}` e `{{CPF}}` e a lista de campos correspondente
- **THEN** o modelo fica disponível para a página do site e a ação aparece no audit

#### Scenario: Placeholder without a field
- **WHEN** o Word usa `{{ENDERECO}}` e a definição não tem o campo `ENDERECO`
- **THEN** o cadastro é recusado e a resposta lista as chaves sem campo

#### Scenario: Non-owner
- **WHEN** quem não é dono tenta cadastrar ou remover um modelo
- **THEN** a plataforma recusa

### Requirement: Public Template Delivery
A plataforma SHALL entregar à página do site, em `GET /api/esign/<domínio>/template/<id>`, a definição dos campos e o arquivo do modelo. A rota SHALL seguir a mesma regra de origem da rota do documento e SHALL NOT revelar modelos de outros sites. O modelo não contém dados de pessoas.

#### Scenario: Page loads a template
- **WHEN** a página do site pede um modelo do próprio site
- **THEN** recebe os campos e o arquivo

#### Scenario: Other origin or other site
- **WHEN** o pedido vem de outra origem, ou pede um modelo de outro site
- **THEN** a resposta é `404`

### Requirement: Generic Form Built from the Template
A plataforma SHALL oferecer um script de formulário que monta, a partir da definição do modelo, os campos, as máscaras, a validação, a escolha entre pessoa física e jurídica, a prévia do texto e o envio para a assinatura. O dono SHALL poder estilizar o resultado com o CSS do próprio site.

#### Scenario: Form follows the template
- **WHEN** o modelo define 12 campos, 3 deles só para pessoa jurídica
- **THEN** o formulário mostra os 12 para pessoa jurídica e os 9 restantes para pessoa física

#### Scenario: Required field missing
- **WHEN** o visitante deixa um campo obrigatório vazio e clica em assinar
- **THEN** nada é enviado e a mensagem de erro em destaque lista os campos que faltam

### Requirement: Starter Template Library
A plataforma SHALL incluir modelos iniciais editáveis: procuração (pessoa física e jurídica), contrato de prestação de serviços, termo de consentimento LGPD, autorização de uso de imagem, declaração de hipossuficiência, contrato de locação e termo de adesão. Copiar um modelo inicial para o site SHALL criar uma cópia independente.

#### Scenario: Copy a starter template
- **WHEN** o dono copia "Termo de consentimento LGPD" para o site e altera o texto
- **THEN** a biblioteca não muda e o site usa a cópia alterada

### Requirement: Filled Document Is Validated by the Server
O documento enviado SHALL continuar a ser validado pelo servidor (tipo, tamanho, limites por IP e por hora). A plataforma SHALL NOT confiar no texto preenchido pelo navegador para decidir permissões, e os dados do formulário SHALL continuar cifrados na ficha e fora do provedor.

#### Scenario: Forged document
- **WHEN** a página envia um arquivo que não é um Word válido
- **THEN** o pedido é recusado e nada é criado no provedor
