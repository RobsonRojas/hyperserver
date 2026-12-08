## ADDED Requirements

### Requirement: Question, Preview and Undo in the Agent Area
A área do agente SHALL mostrar a pergunta da IA com botões para as opções, mostrar a prévia (antes e depois de cada trecho) com os botões Aplicar e Descartar, e, depois de aplicar, mostrar Desfazer. Textos vindos da IA ou do site SHALL ser exibidos como texto, nunca como HTML.

#### Scenario: Preview is shown
- **WHEN** o agente devolve uma prévia
- **THEN** o painel mostra o arquivo, o antes e o depois de cada edição, e os botões Aplicar e Descartar

#### Scenario: Question is shown
- **WHEN** o agente devolve uma pergunta
- **THEN** o painel mostra o texto e um botão por opção

#### Scenario: Undo available after applying
- **WHEN** o dono aplica uma alteração
- **THEN** o botão Desfazer aparece e restaura o estado anterior ao ser usado
