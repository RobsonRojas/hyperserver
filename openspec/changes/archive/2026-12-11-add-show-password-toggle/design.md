## Context

Veja `proposal.md` (Why). O painel é uma página Vue 3 única (`admin-panel/index.html`, `createApp` com template inline no HTML). Os cinco campos de senha repetem o mesmo `<input v-model=... type="password">`; `loginForm`, `registerForm`, `resetForm` e `passwordForm` guardam os valores. O estado de cada tela é trocado por `view.value`, sem recarregar a página.

## Goals / Non-Goals

**Goals:**
- Alternar visibilidade em todos os campos de senha, de forma acessível.
- Nenhuma mudança de API, validação ou armazenamento.
- Um só lugar para o comportamento, em vez de cinco cópias.

**Non-Goals:**
- Medidor de força de senha, gerador de senha ou regras novas.
- Manter a senha visível entre telas ou sessões.
- Mudar `moderation.html`, `report.html` ou `privacy.html` (não têm campo de senha).

## Decisions

- **Componente Vue `PasswordField`**, registrado no `createApp` do painel, com `v-model`, `label`, `id` e `autocomplete`. Alternativa: acrescentar um botão e uma variável `show` por campo. Descartada: são cinco campos e cada um precisaria de estado e HTML próprios; um componente concentra a acessibilidade e a regra de redefinição. O painel já usa Vue por CDN, então o componente cabe no mesmo arquivo, sem dependência nova.
- **Botão com rótulo de texto, "Mostrar" e "Ocultar"**, e `aria-pressed` e `aria-controls`. Alternativa: ícone de olho. Descartada: exige ícone e texto alternativo, e o resto do painel usa só texto e Tailwind; o rótulo textual é claro para leitores de tela e para quem não reconhece o ícone.
- **`type="button"`** para o clique não enviar o formulário, e o foco permanece no botão. O valor digitado fica no `v-model`, que não é afetado.
- **Redefinição da visibilidade** ao desmontar o componente (troca de tela, por `v-if` e `v-else-if` no `view`) e após o envio do formulário. Para o envio, o componente expõe um evento ou observa o fechamento da tela; o mais simples é voltar a `password` quando o valor é limpo ou o formulário é enviado (`@submit` no `<form>` chama um método que o componente atende por uma chave de reinício).
- **Atributo `autocomplete`:** `current-password` no login e na senha atual, `new-password` na criação de conta, na recuperação e na nova senha. Hoje não há atributo; define o comportamento correto dos gerenciadores de senha e é parte de mexer nesses campos.
- **Escopo:** os cinco campos, apesar de o pedido citar login e alteração. Descartada a alternativa de só dois: deixaria criação de conta e recuperação, onde o erro de digitação é mais caro, sem o recurso.

## Risks / Trade-offs

- [Senha visível a quem olha a tela] → o padrão é oculto, volta a oculto ao enviar e ao sair da tela, e o botão é uma ação explícita do usuário.
- [Gerenciadores de senha reagem a `type="text"`] → alternar o tipo é o método padrão; `autocomplete` correto reduz o efeito.
- [Componente novo quebra os testes de navegador que localizam o campo pelo rótulo] → o teste existente usa `label` seguido de `input`; manter a ordem rótulo e campo e conferir `tests/browser/create_site_check.mjs`.
- [Ordem de foco: o botão fica entre o campo e o próximo controle] → aceito; é o comportamento esperado de um campo com ação.

## Migration Plan

1. Implementar o componente e trocar os cinco campos; rodar `tests/browser/run.sh`.
2. Publicar e fazer o deploy com `ops/setup-and-deploy.sh deploy`; sem migração nem re-render.
3. Validar no navegador: login, alterar senha, criar conta e recuperação.
4. Rollback: `ops/rollback.sh`; só interface.
