## ADDED Requirements

### Requirement: Insert Content in Uploaded Sites
Para sites enviados, o agente SHALL poder inserir HTML, CSS ou JavaScript antes ou depois de um trecho existente, indicando o arquivo, o trecho de referência (copiado de `excerpts`, único no arquivo), a posição e o conteúdo. A inserção SHALL passar pelo validador de uploads, respeitar um limite de tamanho, ser publicada de forma atômica e ser descrita na resposta. A inserção SHALL ser recusada dentro do bloco de assinatura da plataforma.

#### Scenario: Script added after an anchor
- **WHEN** o dono pede um comportamento e a IA devolve `insert_in_file` com um trecho de referência único
- **THEN** o conteúdo é inserido no ponto indicado, o site é validado e publicado, e a resposta resume o que foi inserido e onde

#### Scenario: Anchor not unique or not found
- **WHEN** o trecho de referência não existe ou aparece mais de uma vez
- **THEN** nada é alterado e a mensagem diz o motivo, como na substituição

#### Scenario: Validator rejects the result
- **WHEN** o arquivo resultante não passa no validador (por exemplo, script externo não permitido)
- **THEN** nada é publicado e o site anterior continua no ar

#### Scenario: Too large an insertion
- **WHEN** o conteúdo passa do limite configurado
- **THEN** a inserção é recusada sem alterar o site

#### Scenario: Inside the platform block
- **WHEN** a referência ou o ponto de inserção cai dentro de `data-esign-button`
- **THEN** a inserção é recusada
