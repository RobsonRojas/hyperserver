## ADDED Requirements

### Requirement: Prefill From Several Candidate Fields
`data-esign-name-from` e `data-esign-email-from` SHALL aceitar uma lista de seletores separados por vírgula. Ao abrir o formulário, o script SHALL usar o primeiro seletor que apontar para um campo não vazio.

#### Scenario: Two forms, one visible
- **WHEN** o botão tem `data-esign-name-from="#nome-empresa, #nome-pf"` e só `#nome-pf` foi preenchido
- **THEN** "Nome completo" recebe o valor de `#nome-pf`
