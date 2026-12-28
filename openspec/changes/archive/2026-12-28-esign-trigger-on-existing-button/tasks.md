## 1. Plataforma

- [x] 1.1 `esign_button.render_button(..., own_button=False)` e `inject_static` omitem o botão quando a página tem `data-esign-trigger` (repetível; regrava bloco existente)
- [x] 1.2 `esign.js`: `data-esign-trigger` abre/fecha o formulário; `aria-expanded` no gatilho

## 2. Agente

- [x] 2.1 Regra no prompt do `llm_adapter`: acrescentar `data-esign-trigger` ao botão do dono; nunca editar o bloco da plataforma
- [x] 2.2 Teste do prompt/catálogo (a regra está presente)

## 3. Testes

- [x] 3.1 Testes do motor: sem marcador igual ao atual; com marcador sem botão próprio; idempotência; marcador adicionado depois
- [x] 3.2 Teste de navegador: clicar no botão do dono mostra o formulário e o envio cria o pedido
- [x] 3.3 Rodar a suíte do motor e a CI

## 4. Produção

- [ ] 4.1 Com o dono, pedir ao agente em `desmultado-teste-u2` que "Assinar procuração" abra a assinatura; conferir; reverter só se o usuário pedir
