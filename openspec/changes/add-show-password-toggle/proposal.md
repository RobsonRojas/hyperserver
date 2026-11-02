## Why

Nas telas de login e de alteração de senha, os campos de senha são `<input type="password">` simples: o usuário digita sem ver o que escreveu e só descobre um erro de digitação depois de enviar. O pedido é um botão para visualizar a senha digitada nessas duas telas.

O painel (`admin-panel/index.html`) tem cinco campos de senha: login, criação de conta, nova senha da recuperação e, na tela "Alterar senha", senha atual e nova senha. Nenhum tem controle de visibilidade. Pelo mesmo motivo (erro de digitação sem retorno), o botão faz sentido também na criação de conta e na recuperação, onde a senha é definida; deixar esses dois de fora criaria telas inconsistentes.

## What Changes

- Cada campo de senha do painel ganha um botão "Mostrar" / "Ocultar" ao lado do campo, que alterna entre `type="password"` e `type="text"`.
- O pedido cobre login e alteração de senha (senha atual e nova senha). Por consistência, o mesmo botão vale para criação de conta e para a nova senha da recuperação.
- O botão é acessível: é um `<button type="button">` (não envia o formulário), tem rótulo textual que muda com o estado, `aria-pressed` e `aria-controls` apontando para o campo, e funciona por teclado.
- A visibilidade volta para oculta ao sair da tela e após enviar o formulário, para a senha não ficar exposta sem querer.
- Um componente único de campo de senha substitui os cinco `<input>` repetidos.
- Sem **BREAKING**: a API, a validação e o armazenamento da senha não mudam; só a interface.

## Capabilities

### New Capabilities

Nenhuma.

### Modified Capabilities

- `user-auth`: os requisitos de login e de definição/alteração de senha passam a exigir que o usuário possa visualizar a senha digitada.

## Impact

- `admin-panel/index.html`: os cinco campos de senha e o componente do botão.
- `tests/browser/`: caso que alterna a visibilidade no login e na alteração de senha.
- Nenhuma mudança em `edge-host/` nem em `ai-landing-engine/`.
