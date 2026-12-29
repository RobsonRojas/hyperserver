# ai-site-customizer Specification

## Purpose
Enables users to customize a generated site through natural-language commands that the AI agent turns into direct edits of the site's code and embedded data, removing the need for technical knowledge or full manual regeneration.
## Requirements
### Requirement: Natural-Language Customization
The agent SHALL accept user instructions in natural language and route them through template or uploaded-static execution based on the site's customization mapping. The corresponding customization SHALL be applied directly to the site's source files or re-rendering pipeline.

#### Scenario: Change header color by instruction
- **WHEN** the user requests that the header color be changed to a specific color
- **THEN** the agent edits the site's code so the header renders in the requested color

#### Scenario: Change a text by instruction
- **WHEN** the user asks to change a specific text of the site
- **THEN** the agent applies the new text to the relevant file

#### Scenario: Uploaded static mapping is selected
- **WHEN** the site's customization mapping is uploaded-static
- **THEN** the agent uses static-file inventory and mutation tools instead of template data tools

#### Scenario: Template mapping is selected
- **WHEN** the site's customization mapping is template
- **THEN** the agent uses existing structured data and template re-rendering tools

### Requirement: Data-Aware Editing
The agent SHALL be able to read and modify the configuration and catalog items embedded in the site's code, including editing an individual catalog item identified by the user.

#### Scenario: Edit a specific catalog item
- **WHEN** the user asks to change the data of one specific item in the catalog
- **THEN** the agent updates only that item's fields in the site's embedded data

### Requirement: Free-Form Customization
The agent SHALL be permitted to modify the markup, styles and scripts of generated template sites and validated uploaded static sites freely in order to fulfill requests that go beyond structured data editing.

#### Scenario: Request beyond the data model
- **WHEN** the user requests a layout or behavior change not covered by the structured data model
- **THEN** the agent edits the relevant markup, styles or scripts to implement it

#### Scenario: Uploaded static file tree is targeted
- **WHEN** the user requests a change to an uploaded static site
- **THEN** the agent edits only existing allowed HTML, CSS or JavaScript files in that site's validated output directory

### Requirement: Re-render After Change
After applying a change, the agent SHALL publish the delivered static output and trigger re-rendering where template source data requires it.

#### Scenario: Pages updated after an edit
- **WHEN** the agent changes an item's data or a template site's code
- **THEN** the affected pages are re-rendered and the change is visible in the delivered HTML

#### Scenario: Uploaded files published after an edit
- **WHEN** the agent changes an uploaded HTML, CSS or JavaScript file
- **THEN** the validated files replace their previous published versions and the rendered site view refreshes without template re-rendering

### Requirement: Change Scoping
The agent SHALL apply the requested change while preserving unrelated content and the site structure.

#### Scenario: Targeted change preserves the rest
- **WHEN** the user changes one text or one catalog item
- **THEN** the other texts, items and the overall structure of the site remain unchanged

### Requirement: Change Reporting
The agent SHALL report which files were modified and provide a summary of the applied change.

#### Scenario: Summary after customization
- **WHEN** the agent completes a customization
- **THEN** it reports the files it modified and a short summary of the change

### Requirement: Ownership and Permissions
The system SHALL ensure only the site owner can customize their site.

#### Scenario: Owner customizes
- **WHEN** the site owner opens the rendered site with agent
- **THEN** the agent is enabled

#### Scenario: Non-owner cannot customize
- **WHEN** a non-owner attempts to access agent controls
- **THEN** the system denies or hides customization features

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

### Requirement: Signature Prefill Tool
Para sites enviados com assinatura ativa, o agente SHALL ter a ferramenta `set_esign_prefill`, que recebe a página, o botão do dono e os seletores dos campos de nome e e-mail, garante o marcador `data-esign-trigger` nesse botão e grava `data-esign-name-from` e `data-esign-email-from`. A ferramenta SHALL recusar um seletor que não exista na página ou que aponte para dentro do bloco da plataforma, e SHALL ser repetível sem duplicar atributos.

#### Scenario: Name and e-mail from the page form
- **WHEN** o dono pede que o nome da assinatura venha do formulário da página
- **THEN** o botão do dono fica com `data-esign-trigger` e os atributos com os seletores dos campos escolhidos, e o resto da página não muda

#### Scenario: Selector does not exist
- **WHEN** a IA indica um seletor que não existe na página
- **THEN** nada é alterado e a mensagem diz que o campo não foi encontrado

#### Scenario: Repeating the instruction
- **WHEN** o mesmo pedido é feito de novo
- **THEN** a página fica igual, sem atributos duplicados

### Requirement: Signature Context in the Inventory
Para sites enviados, o inventário enviado à IA SHALL dizer se a assinatura está ativa, quais botões do dono a abrem e quais campos de formulário a página tem fora do bloco da plataforma (id, nome, rótulo, tipo e formulário). Valores digitados e o conteúdo do bloco da plataforma NÃO SHALL ser enviados.

#### Scenario: Page fields are listed
- **WHEN** a página tem campos `nome` e `email` em um formulário
- **THEN** o inventário os lista com id, rótulo e tipo, sem valores

### Requirement: Honest Not-Understood Message
Quando a IA responde que não consegue atender um pedido em um site enviado, a mensagem mostrada SHALL conter o motivo informado pela IA, limitado em tamanho, seguido dos exemplos de instruções. A mensagem genérica de "cite o texto exato" SHALL ser usada apenas quando a instrução cita um texto que não existe no site.

#### Scenario: AI explains why it cannot do it
- **WHEN** a IA responde `noop` com um motivo
- **THEN** a resposta `422` traz esse motivo e os exemplos, e não a mensagem de texto não encontrado

#### Scenario: Quoted text not in the site
- **WHEN** o pedido cita um texto que não está em nenhum arquivo
- **THEN** a mensagem continua pedindo o texto exato

### Requirement: Leitura estruturada de arquivos grandes
O agente SHALL poder pedir o resumo de um arquivo (formulários, campos, botões, scripts, tamanho) e ler uma faixa de linhas, para editar arquivos acima do limite de leitura por chamada sem varrê-los às cegas.

#### Scenario: Resumo de uma página grande
- **WHEN** o agente pede o resumo de uma página de 350 KB
- **THEN** recebe a lista de formulários, campos, botões e blocos de script com a linha de cada um, em um resultado dentro do limite de tamanho da ferramenta

#### Scenario: Faixa de linhas
- **WHEN** o agente pede as linhas 300 a 340
- **THEN** recebe só esse trecho

### Requirement: Orçamento por tarefa composta
Pedidos que combinam várias ligações (modelo, campos, anexos e botão) SHALL ter um limite de passos e de custo próprio, maior que o de uma edição simples, e SHALL registrar o consumo. Ao esgotar o limite, o agente SHALL parar sem gravar uma edição pela metade e informar o que concluiu.

#### Scenario: Tarefa composta dentro do limite
- **WHEN** o dono pede a ligação completa de uma procuração
- **THEN** o agente conclui dentro do limite da tarefa composta

#### Scenario: Limite esgotado
- **WHEN** o limite acaba antes da verificação passar
- **THEN** nenhum arquivo é alterado e a resposta lista o que faltou

### Requirement: Cenários de fluxo de documento na avaliação
O conjunto de avaliação SHALL incluir cenários de fluxo de documento: uma página sem assinatura, o pedido do dono e o comportamento esperado conferido em navegador (campos preenchidos, Word com os marcadores trocados, anexos no CRM, botão que leva à assinatura). A IA SHALL ser religada em produção apenas depois que esses cenários atingirem a meta do design e o conjunto determinístico anterior seguir intacto.

#### Scenario: Cenário aprovado
- **WHEN** a avaliação roda o cenário da procuração de pessoa física
- **THEN** o resultado passa só se o Word, os anexos e o envio conferem com o esperado

#### Scenario: Regressão do conjunto antigo
- **WHEN** qualquer pedido do conjunto determinístico deixa de ser resolvido sem IA
- **THEN** a avaliação falha

