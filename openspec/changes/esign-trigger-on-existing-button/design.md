## Decisões

- **Marcador no HTML do dono, não configuração no painel.** O agente de IA já edita a marcação do dono; um atributo evita nova tela e funciona em qualquer página enviada.
- **`esign.js`**: `init` aceita como gatilho `[data-esign-open]` do bloco ou, na falta dele, todos os `[data-esign-trigger]` do documento. O clique faz o mesmo toggle (`hidden`, `aria-expanded` no gatilho).
- **`esign_button.render_button(domain, available, own_button=True)`**: com `own_button=False` omite o `<button data-esign-open>`. `inject_static` passa `own_button=False` quando a página contém `data-esign-trigger` (fora do bloco). Como `inject_static` é repetível, o bloco existente é regravado.
- **Sem JavaScript**: o botão do dono não faz nada; o `<noscript>` do bloco continua avisando.
- **Botão do dono que já tem lógica própria** (ex.: envia o formulário da página): o marcador soma o toggle; não remove os outros ouvintes.
- **Agente**: o prompt do sistema ganha uma regra: para ligar um botão do dono à assinatura, acrescentar `data-esign-trigger` à tag do botão via `replace_in_file`; nunca editar `data-esign-button`.
- Risco: o marcador numa página sem bloco não faz nada. Aceito; a assinatura precisa estar ativa nessa página.
