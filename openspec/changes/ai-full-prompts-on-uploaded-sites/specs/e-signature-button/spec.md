## ADDED Requirements

### Requirement: Prefill Signature Form From Page Fields
Um elemento `data-esign-trigger` SHALL aceitar `data-esign-name-from` e `data-esign-email-from`, cada um com um seletor CSS de um campo da página. Ao abrir o formulário, o script SHALL copiar o valor do campo apontado para o campo correspondente do formulário de assinatura quando este estiver vazio. O valor SHALL ser usado só como texto de campo, nunca como HTML.

#### Scenario: Name taken from the page form
- **WHEN** o botão tem `data-esign-name-from="#nome"` e o visitante digitou "Maria Souza" em `#nome`
- **THEN** ao clicar no botão, "Nome completo" do formulário de assinatura vem com "Maria Souza"

#### Scenario: Visitor already typed in the signature form
- **WHEN** "Nome completo" já tem um valor digitado pelo visitante
- **THEN** o script não o sobrescreve

#### Scenario: Selector matches nothing
- **WHEN** o seletor não encontra elemento, ou é inválido
- **THEN** o formulário abre vazio, sem erro no console

#### Scenario: No attributes
- **WHEN** o botão não tem os atributos
- **THEN** o comportamento é o atual
