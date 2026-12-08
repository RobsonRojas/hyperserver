## ADDED Requirements

### Requirement: Provider Selection From the Environment
O provedor de IA SHALL ser escolhido por `LLM_PROVIDER_PRIMARY` e `LLM_PROVIDER_FALLBACK`, aceitando `anthropic` e `google` (com `gemini` como apelido). Cada provedor SHALL usar a sua própria chave, em qualquer papel: `ANTHROPIC_API_KEY` para `anthropic` e `GOOGLE_AI_API_KEY` para `google`. Quando o modelo do papel estiver vazio, SHALL valer o modelo padrão do provedor escolhido. Um provedor repetido nos dois papéis SHALL ser usado uma única vez, e um provedor sem chave SHALL ser ignorado.

#### Scenario: Gemini as the primary provider
- **WHEN** `LLM_PROVIDER_PRIMARY=gemini` e só `GOOGLE_AI_API_KEY` está definida
- **THEN** as chamadas vão ao Gemini com essa chave e nunca com a da Anthropic

#### Scenario: Anthropic stays the default
- **WHEN** nenhuma variável de provedor é definida e `ANTHROPIC_API_KEY` existe
- **THEN** o provedor primário é a Anthropic com o modelo padrão, como antes

#### Scenario: Unknown provider name
- **WHEN** o nome do provedor não é conhecido
- **THEN** ele é ignorado e o agente age como sem provedor configurado (`no_key`), sem expor o valor configurado

### Requirement: Agent Loop on the Configured Provider
O agente em ciclo SHALL usar o provedor primário configurado que tenha chave, seja Anthropic ou Google, com as mesmas ferramentas, limites, prévia e desfazer.

#### Scenario: Loop with Gemini
- **WHEN** o provedor primário é o Gemini e o pedido precisa de leitura antes de editar
- **THEN** o ciclo lê, edita e termina em uma prévia, como com a Anthropic

#### Scenario: Provider failure
- **WHEN** o provedor responde 401, 403, 429 ou 5xx
- **THEN** o motivo fixo (`auth`, `server`, `config`) chega ao painel, sem o texto do provedor

### Requirement: Cost per Provider
O custo de cada chamada SHALL ser estimado pelo preço do modelo usado, com um preço padrão por provedor para modelos fora da tabela, e SHALL contar no orçamento mensal.

#### Scenario: Unknown Gemini model
- **WHEN** o modelo configurado é um modelo do Gemini fora da tabela
- **THEN** o custo usa o preço padrão do Gemini, não o da Anthropic

### Requirement: Provider Check for Operators
`ops/check-llm.sh` SHALL verificar o provedor primário configurado (Anthropic ou Google) com um pedido mínimo e informar o resultado, sem imprimir a chave.

#### Scenario: Gemini key refused
- **WHEN** o provedor primário é o Gemini e a chave é recusada
- **THEN** o comando sai com erro, mostra o status e não contém parte da chave
