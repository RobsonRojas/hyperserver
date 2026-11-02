## Context

Veja `proposal.md` (Why). O bloco "Configuração" do editor itera `editorFields('site')` e desenha cada campo como `<input type="text">`, ligando `@input` a `setByPath` e `clearError`. O descritor que vem de `GET /api/sites/<domínio>/content` já traz `type` por campo (`"color"` para `site.header.color`). O valor salvo passa por `normalize_color`, então fica em `#rrggbb` ou `#rgb` minúsculo; sites antigos ou criados pelo agente podem ter forma curta. O `<input type="color">` nativo só aceita `#rrggbb` de 6 dígitos.

## Goals / Non-Goals

**Goals:**
- O campo de cor é um seletor, não uma caixa de texto.
- Abrir o editor mostra a cor atual correta, em qualquer forma salva.
- A renderização por tipo serve a futuros campos de cor sem novo código.

**Non-Goals:**
- Paleta fixa de cores predefinidas ou biblioteca de seletor de terceiros.
- Mudar a validação, o formato salvo ou a API.
- Permitir digitar o código no editor (o código aparece só para leitura).

## Decisions

- **`<input type="color">` nativo.** Não adiciona dependência, já é acessível por teclado e abre o seletor do sistema. Alternativa: biblioteca de seletor (por exemplo, Pickr). Descartada: dependência externa e mais código para um único campo, numa página que já carrega bibliotecas por CDN.
- **Renderização por tipo, não por caminho.** O `v-for` passa a escolher o controle por `f.type`: `color` desenha o seletor, os demais ficam como estão. Alternativa: tratar `site.header.color` diretamente. Descartada: acopla o painel a um caminho e ignora o `type` que o descritor já fornece.
- **Normalização só para exibição.** Uma função converte `#rgb` em `#rrggbb` e nomes de cor em hexadecimal (mesma tabela do backend, ou o valor devolvido já normalizado) para alimentar o seletor. O modelo só muda quando o dono escolhe uma cor, então abrir e salvar sem mexer não altera o dado. Alternativa: normalizar ao carregar. Descartada: marcaria o formulário como alterado sem ação do usuário (`editorDirty`).
- **Código mostrado como texto somente leitura** ao lado do seletor, com o rótulo "Cor do cabeçalho" sem o exemplo. Atende ao pedido (não é campo de texto) e mantém a informação visível. O rótulo é do descritor em `content_api.py`; muda lá para o painel continuar guiado pelo backend.
- **Interação com pré-visualização automática.** O seletor dispara `input` continuamente enquanto o dono arrasta a cor. Isso é coberto pelo atraso da pré-visualização (change `add-automatic-editor-preview`); sem ela, nada muda no comportamento.

## Risks / Trade-offs

- [Valor salvo inválido ou vazio quebra o seletor] → cair para uma cor padrão (`#1e3a8a`, o padrão do renderizador) só na exibição, sem gravar.
- [Nome de cor sem equivalente no painel] → a exibição usa a mesma tabela de nomes do backend; nomes desconhecidos já são rejeitados na validação.
- [Teste de navegador atual digita no campo pelo rótulo antigo] → atualizar `content_editor_check.mjs` para o novo rótulo e para definir o valor do seletor.
- [Seletor nativo varia por navegador e sistema] → aceito; todos os navegadores atuais suportam `type="color"`.

## Migration Plan

1. Implementar painel, rótulo do descritor e testes; rodar `tests/browser/run.sh` e a suíte do engine.
2. Publicar e fazer o deploy com `ops/setup-and-deploy.sh deploy`.
3. Validar no navegador: abrir o editor de um site com cor curta, escolher uma cor, ver a pré-visualização e salvar.
4. Rollback: `ops/rollback.sh`; sem migração de dados, o formato salvo não muda.
