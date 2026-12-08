## ADDED Requirements

### Requirement: Bounded Agent Loop
Para qualquer tipo de site (enviado ou de modelo), o agente SHALL poder usar ferramentas de leitura antes de escolher uma edição, em até `LLM_AGENT_MAX_STEPS` passos (padrão 6) e dentro de `LLM_AGENT_MAX_USD` por pedido (padrão 0,15). Ao estourar um limite, o agente SHALL parar sem aplicar nada e dizer o motivo. Cada passo SHALL respeitar o orçamento mensal e ser registrado no log de uso.

#### Scenario: Reading before editing
- **WHEN** o pedido cita um rótulo que só existe dentro de um script
- **THEN** a IA busca o texto, lê o trecho e só então escolhe a edição, e a edição é a prévia mostrada ao dono

#### Scenario: Template site
- **WHEN** o dono de um site de modelo pede uma mudança que o interpretador simples não entende
- **THEN** o mesmo ciclo roda com as ferramentas de modelo e termina em uma prévia do que vai mudar

#### Scenario: Step limit
- **WHEN** a IA não escolhe uma edição em `LLM_AGENT_MAX_STEPS` passos
- **THEN** nada é alterado e a resposta diz que o pedido ficou grande demais, sugerindo dividi-lo

#### Scenario: Cost limit
- **WHEN** o custo acumulado do pedido passa de `LLM_AGENT_MAX_USD`
- **THEN** o ciclo para sem aplicar nada

### Requirement: Read Tools
O agente SHALL ter `search_in_files` (texto ou expressão regular, até 20 resultados, cada um com o arquivo, a posição e um trecho curto) e `read_range` (arquivo, posição inicial e tamanho, até 4000 caracteres). As duas SHALL poder ler dentro de scripts e SHALL NOT escrever. O bloco de assinatura da plataforma SHALL ficar fora dos resultados.

#### Scenario: Search inside a script
- **WHEN** a IA busca "sócio administrador"
- **THEN** o resultado inclui o trecho do script em que o texto aparece

#### Scenario: Result size
- **WHEN** a busca tem mais de 20 ocorrências
- **THEN** só as 20 primeiras voltam, com a indicação de que há mais

### Requirement: Ask the Owner
A IA SHALL poder devolver uma pergunta curta com até 4 opções (`ask_user`). A resposta SHALL ser enviada junto à sessão e o ciclo SHALL continuar com ela. Uma sessão aguardando resposta SHALL expirar em 15 minutos, sem aplicar nada.

#### Scenario: Question and answer
- **WHEN** a IA pergunta "qual campo guarda o nome?" com as opções `#nome` e `#razao`
- **THEN** o painel mostra a pergunta; ao escolher uma opção, o ciclo continua e chega à prévia

#### Scenario: Expired session
- **WHEN** o dono responde depois de 15 minutos
- **THEN** a resposta é recusada com o motivo e nada é aplicado

### Requirement: Preview Before Publishing
As edições escolhidas pela IA em um ciclo SHALL ser gravadas em staging e NÃO SHALL ser publicadas até o dono confirmar. A prévia SHALL trazer, por edição, o arquivo, o trecho antes e o trecho depois (cada um limitado em tamanho). Confirmar SHALL validar e publicar de forma atômica e consumir a quota; descartar SHALL apagar o staging sem consumir.

#### Scenario: Confirm
- **WHEN** o dono confirma a prévia
- **THEN** o site é validado e publicado, a quota é consumida uma vez e o staging é apagado

#### Scenario: Discard
- **WHEN** o dono descarta a prévia
- **THEN** o site não muda e a quota não é consumida

#### Scenario: Site changed meanwhile
- **WHEN** o site foi alterado por outra via depois da prévia ser criada
- **THEN** a confirmação é recusada e pede para repetir o pedido

### Requirement: Same Flow for Every Site Type
A pergunta, a prévia, aplicar, descartar e desfazer SHALL funcionar do mesmo modo para sites enviados e de modelo. A prévia SHALL ser calculada em uma cópia do site, sem publicar nada, e aplicar SHALL reaplicar as mesmas edições no site real, restaurando o estado anterior se uma delas falhar.

#### Scenario: Failure in the middle
- **WHEN** a segunda de duas edições falha ao aplicar
- **THEN** o site volta ao estado anterior à primeira e a resposta diz que nada foi alterado

### Requirement: Undo the Last AI Change
Depois de aplicar uma alteração, o painel SHALL oferecer desfazer, que restaura os arquivos como estavam antes dessa alteração. Só a última alteração SHALL poder ser desfeita.

#### Scenario: Undo
- **WHEN** o dono desfaz a última alteração
- **THEN** os arquivos voltam ao estado anterior, de forma atômica, e desfazer de novo não faz nada

### Requirement: Stronger Model on Demand
Quando `LLM_AGENT_STRONG_MODEL` estiver configurado e o modelo simples terminar sem edição nem pergunta, o agente SHALL tentar uma vez com o modelo forte, dentro do mesmo teto de custo e do orçamento mensal.

#### Scenario: Retry with the stronger model
- **WHEN** o modelo simples responde que não conseguiu e o modelo forte está configurado
- **THEN** o agente repete o pedido uma vez com o modelo forte
