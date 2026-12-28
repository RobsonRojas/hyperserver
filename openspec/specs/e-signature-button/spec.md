# e-signature-button Specification

## Purpose
Lets a site page send a document and the signer to the configured e-signature provider and take the visitor to the provider's signing page, keeping the page data in the site CRM.
## Requirements
### Requirement: Sign the Document Sent by the Page
A plataforma SHALL oferecer `POST /api/esign/<domínio>/document`, que recebe do visitante, pela página do site, um documento (`document.name` e `document.docx_b64` ou `document.pdf_b64`), o signatário (`signer.name`, `signer.email`) e o consentimento, cria o pedido de assinatura no provedor configurado com esse documento e responde `{"sign_url": ..., "state": "pending"}` (ou `embed`, quando o provedor não tem link). A rota SHALL funcionar sem que o dono tenha cadastrado um documento fixo.

#### Scenario: Page sends its document
- **WHEN** a página envia a procuração em Word e o signatário, com o consentimento
- **THEN** o pedido é criado no provedor com esse documento e a resposta traz o link de assinatura

#### Scenario: Fixed document flow unchanged
- **WHEN** o visitante usa o botão da plataforma
- **THEN** o documento fixo é assinado como antes

#### Scenario: No provider configured
- **WHEN** o site não tem provedor de assinatura
- **THEN** a resposta é `409` com o código `esign_provider_missing`

### Requirement: Abuse Limits on the Document Route
A rota SHALL aceitar só requisições da mesma origem do site, SHALL respeitar o limite por IP e o limite por hora por site dos pedidos de assinatura, SHALL recusar documentos acima do tamanho máximo configurado (o mesmo dos envios do CRM) e SHALL recusar um tipo que os primeiros bytes não confirmem (`%PDF-` para PDF e a assinatura de arquivo zip com `word/document.xml` listado para Word). Quando o corpo trouxer um token, ele SHALL ser válido e de uso único.

#### Scenario: Too large
- **WHEN** o documento passa do tamanho máximo
- **THEN** a resposta é `413` ou `422` com o código `esign_file_invalid`, e nenhum pedido é criado

#### Scenario: Wrong type
- **WHEN** o documento diz ser PDF ou Word e os bytes não conferem
- **THEN** a resposta é `422` com `esign_file_invalid`, e nada é enviado ao provedor

#### Scenario: Hourly cap
- **WHEN** o site já atingiu o limite de pedidos na última hora
- **THEN** a resposta é `429` com `esign_rate_limited`

#### Scenario: Token reused
- **WHEN** o mesmo token de uso único é enviado duas vezes
- **THEN** o segundo pedido é recusado com `409` e `esign_token_used`

#### Scenario: Another origin
- **WHEN** a requisição vem de outra origem
- **THEN** a resposta é `404`, como nas demais rotas públicas de assinatura

### Requirement: Page Data Stays in the Site CRM
O campo `dados` enviado pela página, quando houver, SHALL ser guardado cifrado no registro do pedido no CRM do site, com o limite de tamanho dos campos do CRM, e NÃO SHALL ser enviado ao provedor.

#### Scenario: Extra data not forwarded
- **WHEN** a página envia `dados` com CNH, veículo e endereço
- **THEN** o provedor recebe só o documento e o nome e e-mail do signatário, e o dono vê `dados` no registro do CRM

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

### Requirement: Botão padronizado
O sistema SHALL renderizar um botão "Assinar documento" idêntico para todos os provedores, com rótulo, acessibilidade e estilo do tema do site, sem expor o nome do provedor no HTML estático.

#### Scenario: Qualquer provedor
- **WHEN** o site usa ZapSign, e depois o dono troca para Clicksign
- **THEN** o HTML do botão não muda

#### Scenario: Acessibilidade
- **WHEN** o botão é renderizado
- **THEN** ele é um elemento focável com rótulo textual e funciona por teclado

### Requirement: Abrir o assinador
Ao ser acionado, o botão SHALL pedir uma solicitação de assinatura ao sistema e abrir o assinador do provedor com o link devolvido, mostrando estado de carregamento e mensagem de erro.

#### Scenario: Sucesso
- **WHEN** o visitante clica no botão e a solicitação é criada
- **THEN** o assinador do provedor abre na mesma janela ou em nova janela

#### Scenario: Provedor sem link direto
- **WHEN** o provedor não devolve um link de assinatura e oferece um assinador embutido (Clicksign)
- **THEN** o botão carrega o script do assinador a partir de um endereço fixo no código da página, mostra o assinador dentro da própria página e nunca carrega script indicado pela resposta do servidor

#### Scenario: Página de assinatura embutida
- **WHEN** o provedor oferece a página de assinatura para ser exibida em um quadro (D4Sign)
- **THEN** o botão monta o quadro a partir de um host fixo no código, do id do documento validado e do nome e e-mail que o visitante digitou, aceita mensagens só da origem do quadro e mostra a conclusão, sem tratar a mensagem como prova de assinatura

#### Scenario: Falha
- **WHEN** a solicitação falha
- **THEN** o botão mostra uma mensagem clara e permite tentar de novo, sem expor detalhes internos

#### Scenario: Duplo clique
- **WHEN** o visitante clica duas vezes
- **THEN** só uma solicitação é criada

### Requirement: Botão indisponível sem provedor
O sistema SHALL mostrar o botão como indisponível, sem acionar nada, quando o site não tem provedor ativo.

#### Scenario: Site sem provedor
- **WHEN** a página é publicada sem provedor configurado
- **THEN** o botão aparece desabilitado com uma explicação

### Requirement: Inserção em páginas
O sistema SHALL permitir inserir o botão em qualquer página do site e no template `triagem`, informando o documento a assinar.

#### Scenario: Página com o botão
- **WHEN** o dono inclui o botão em uma página
- **THEN** a página publicada contém o botão e nenhum segredo do provedor

#### Scenario: Sem JavaScript
- **WHEN** o navegador não executa JavaScript
- **THEN** a página mostra um aviso de que a assinatura exige JavaScript

### Requirement: Owner Button As Signature Trigger
Um elemento da página do dono marcado com `data-esign-trigger` SHALL abrir e fechar o formulário de assinatura do bloco da plataforma. Quando a página contém esse marcador, a plataforma SHALL inserir o bloco sem o seu próprio botão "Assinar documento". Sem marcador, o comportamento atual SHALL ser mantido.

#### Scenario: Owner button opens the form
- **WHEN** a página tem `<button data-esign-trigger>Assinar procuração</button>` e a assinatura está ativa
- **THEN** o bloco da plataforma não mostra o botão "Assinar documento"
- **AND** clicar no botão do dono mostra o formulário (nome, e-mail, consentimento)

#### Scenario: No marker keeps the platform button
- **WHEN** a página não tem `data-esign-trigger`
- **THEN** o bloco traz o botão "Assinar documento" como antes

#### Scenario: Marker added after the block exists
- **WHEN** o dono adiciona o marcador a uma página que já tem o bloco e a assinatura é republicada
- **THEN** o bloco é regravado sem o botão próprio, e repetir a operação não muda a página

#### Scenario: Agent adds the marker
- **WHEN** o dono pede ao agente que o botão "Assinar procuração" abra a assinatura
- **THEN** o agente adiciona `data-esign-trigger` a esse botão, sem editar o bloco da plataforma

### Requirement: Prefill From Several Candidate Fields
`data-esign-name-from` e `data-esign-email-from` SHALL aceitar uma lista de seletores separados por vírgula. Ao abrir o formulário, o script SHALL usar o primeiro seletor que apontar para um campo não vazio.

#### Scenario: Two forms, one visible
- **WHEN** o botão tem `data-esign-name-from="#nome-empresa, #nome-pf"` e só `#nome-pf` foi preenchido
- **THEN** "Nome completo" recebe o valor de `#nome-pf`

