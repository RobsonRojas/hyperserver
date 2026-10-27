## Why

Na seção "Meus sites", o botão "Criar site" não abre o formulário de criação. A
tela continua mostrando a lista e, quando não há sites, a mensagem "Você ainda
não criou nenhum site. Clique em “Criar site” para começar." A causa está no
roteamento do painel: o link aponta para `#/sites/create`, mas o roteador lê só o
primeiro segmento do hash (`sites`) e a rota `create` só é reconhecida como
`#/create`. Nenhum link do painel usa `#/create`, então o fluxo de criação de site
fica inacessível pela interface.

## What Changes

- O roteador do painel passa a reconhecer `#/sites/create` e abre o formulário de
  seleção de template.
- O link "Criar site" continua apontando para `#/sites/create`.
- `#/create` continua funcionando, por compatibilidade com links antigos.
- Nenhuma mudança no backend, na API nem no modelo de dados.

## Capabilities

### New Capabilities

_(nenhuma)_

### Modified Capabilities

- `sites-management`: o requisito "Create Site Flow" passa a valer também quando o
  usuário chega ao fluxo pelo botão "Criar site" da lista de sites.
