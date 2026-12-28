## ADDED Requirements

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
