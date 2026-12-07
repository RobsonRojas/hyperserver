## Decisões

- **Duas camadas, a primeira sem código gerado.** O caso comum (nome e e-mail vindos de um formulário da página) é resolvido por atributos que o `esign.js` da plataforma interpreta; a IA só escreve atributos. Isso é seguro e testável.
- **`esign.js`**: ao abrir (clique no gatilho), para cada atributo `data-esign-name-from` / `data-esign-email-from` do gatilho, `document.querySelector` dentro de `try/catch`; `value` do campo (ou `textContent` trimado se não for campo) vai para `form.elements.name/email` se estiverem vazios, via `.value` (nunca innerHTML).
- **`insert_in_file`**: argumentos `file`, `anchor`, `position` (`before` | `after`), `content`. `anchor` precisa existir exatamente uma vez (mesma regra de `replace_in_file`) e fora do bloco da plataforma; o ponto de inserção também. O arquivo novo vai por `_publish_static_files`, que já valida, grava em staging e troca atomicamente.
- **Limite**: `LLM_INSERT_MAX_CHARS` (padrão 6000).
- **Validador**: o de uploads decide o que é permitido (por exemplo, sem scripts de fora); a IA não ganha permissão que um upload não teria.
- **Resposta**: `summary` passa a dizer "inserido em <arquivo> depois de <trecho curto>" e o painel mostra o trecho inserido (truncado), para o dono ver o que a IA escreveu.
- **Reversão**: cada publicação é uma release quando `RELEASES_ENABLED`; sem isso, o painel orienta a pedir a troca inversa.
- **Prompt**: regra nova com a escolha: preencher assinatura → atributos; outro comportamento → `insert_in_file`; texto → `replace_in_file`.
- Riscos: o código gerado pode não funcionar no site; mitigado por validador, limite, resumo visível e reversão. Fica fora: remover ou mover blocos grandes, e reescrever um arquivo inteiro.
- **Trava própria da inserção** (descoberta ao implementar): o validador de uploads não recusa scripts externos, então `insert_in_file` recusa por conta própria conteúdo com `<script src>`, `<iframe>`, `<object>`, `<embed>`, `<link href>` ou `@import`/`import()` de outro endereço. Um upload do dono continua podendo ter isso; só a IA não.
