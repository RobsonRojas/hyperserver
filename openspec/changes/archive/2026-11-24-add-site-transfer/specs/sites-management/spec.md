## ADDED Requirements

### Requirement: Transfer Site Button And Form
A visualização do site e a tela de edição de conteúdo SHALL exibir, apenas ao dono, um botão "Transferir site" que abre um formulário em duas etapas: (1) informar o e-mail do usuário destinatário; (2) informar o token recebido por e-mail para confirmar. O formulário SHALL permitir cancelar a transferência pendente.

#### Scenario: Button in site view
- **WHEN** o dono abre a visualização de um site
- **THEN** o botão "Transferir site" está visível

#### Scenario: Button in content editor
- **WHEN** o dono abre a edição de conteúdo do site
- **THEN** o botão "Transferir site" está visível

#### Scenario: Token step after request
- **WHEN** o dono informa o e-mail do destinatário e envia
- **THEN** o formulário mostra o campo de token, informa que o token foi enviado ao e-mail do dono e que expira em 15 minutos

#### Scenario: Confirmation completes
- **WHEN** o dono informa o token correto e confirma
- **THEN** o formulário informa o sucesso e o site deixa de aparecer em "Meus sites"
