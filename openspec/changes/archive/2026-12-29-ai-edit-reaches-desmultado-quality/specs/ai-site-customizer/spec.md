## ADDED Requirements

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
