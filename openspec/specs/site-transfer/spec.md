# site-transfer Specification

## Purpose
Permite que o dono transfira um site a outro usuário, confirmando a ação com um token de uso único enviado por e-mail ao próprio dono.
## Requirements
### Requirement: Request Transfer
O dono de um site SHALL poder solicitar a transferência informando o e-mail do usuário destinatário. O sistema SHALL gerar um token de confirmação e enviá-lo por e-mail ao endereço do dono que realiza a transferência. O token SHALL NOT ser exibido na resposta fora do modo de desenvolvimento.

#### Scenario: Owner requests transfer
- **WHEN** o dono autenticado informa o e-mail de um usuário existente (diferente dele) para um site seu
- **THEN** o sistema cria uma transferência pendente, envia o token por e-mail ao dono e responde que o token foi enviado

#### Scenario: Non-owner cannot request
- **WHEN** um usuário que não é dono do site solicita a transferência
- **THEN** o sistema responde 404 e não cria transferência

#### Scenario: Unknown or same recipient
- **WHEN** nenhum usuário possui o e-mail informado, o e-mail é inválido ou pertence ao próprio dono
- **THEN** o sistema rejeita com erro de validação e não envia e-mail

#### Scenario: Owner without e-mail
- **WHEN** o dono não possui e-mail cadastrado
- **THEN** o sistema rejeita a solicitação informando que um e-mail é necessário, sem criar transferência

### Requirement: Token Security
O token SHALL ser aleatório e imprevisível, persistido apenas como hash SHA-256, de uso único, e SHALL expirar 15 minutos após a emissão. Após 5 confirmações com token incorreto, a transferência SHALL ser invalidada. Nova solicitação para o mesmo site SHALL invalidar a pendente anterior. O token em texto claro SHALL NOT aparecer em logs.

#### Scenario: New request invalidates previous
- **WHEN** o dono solicita nova transferência com outra pendente
- **THEN** o token anterior deixa de ser aceito

#### Scenario: Expired token rejected
- **WHEN** o dono confirma com token emitido há mais de 15 minutos
- **THEN** o sistema rejeita com resposta genérica e nada é alterado

#### Scenario: Too many attempts
- **WHEN** o dono informa token incorreto 5 vezes
- **THEN** a transferência é invalidada e é necessário solicitar novamente

### Requirement: Confirm Transfer With Token
O dono SHALL confirmar a transferência informando o token no formulário de transferência. Com token válido, o site SHALL passar ao destinatário e o token SHALL ser consumido. Somente o dono atual pode confirmar.

#### Scenario: Owner confirms
- **WHEN** o dono informa o token válido recebido por e-mail
- **THEN** o site é atribuído ao destinatário, o token é marcado como usado, e o site some de "Meus sites" do dono e aparece na lista do destinatário

#### Scenario: Invalid token
- **WHEN** o token é desconhecido, expirado, usado ou cancelado
- **THEN** o sistema responde 400 com mensagem genérica e a propriedade não muda

#### Scenario: Site data follows
- **WHEN** a transferência é concluída
- **THEN** domínio, conteúdo, domínios personalizados e leads permanecem vinculados ao site, sob o novo dono

### Requirement: Cancel Transfer
O dono SHALL poder cancelar a transferência pendente, invalidando o token.

#### Scenario: Owner cancels
- **WHEN** o dono cancela a transferência pendente
- **THEN** o token deixa de ser aceito

### Requirement: Transfer Notification
Ao concluir, o sistema SHALL notificar o destinatário por e-mail (best effort), sem incluir o token.

#### Scenario: Completion notice
- **WHEN** a transferência é concluída
- **THEN** o destinatário recebe e-mail informando que recebeu o site, sem token
