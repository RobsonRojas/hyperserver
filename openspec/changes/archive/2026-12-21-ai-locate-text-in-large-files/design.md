## Context

`build_inventory` (ramo de site de upload) lista os arquivos `.html/.css/.js` e envia `fh.read(12000)` de cada um como `file_previews`. O modelo escolhe uma ferramenta; para texto solto usa `replace_in_file(relpath, old, new)`, e `replace_in_uploaded_file` exige que `old` exista literalmente. O edge dá 60 s ao agente e o adaptador usa `LLM_TIMEOUT_SECONDS` (10 s por chamada), então o desenho precisa ser de **uma chamada**.

Medido no `Desmultado.html` de teste: 354 891 bytes, 317 345 deles em `<script>`, 3 228 em `<style>`, o título em 32 726. A prévia de 12 000 caracteres cobre só o começo.

## Goals / Non-Goals

**Goals:** o modelo recebe o trecho certo de qualquer posição do arquivo; custo por instrução limitado; edição só quando o alvo é inequívoco.

**Non-Goals:** reescrever páginas inteiras, editar scripts embutidos, trocar o catálogo de ferramentas, indexar o site entre instruções (sem estado).

## Decisions

1. **Recuperação local, não uma ferramenta de busca.** A plataforma localiza os trechos e os inclui no prompt. Alternativa descartada: dar ao modelo uma ferramenta `search_in_files` e fazer duas ou mais chamadas. Ela é mais flexível, mas dobra latência e custo, não cabe no tempo atual por chamada, e o catálogo de ferramentas é deliberadamente fechado. Fica como evolução se a recuperação local se mostrar insuficiente.
2. **Dois blocos de contexto por arquivo.**
   - *Mapa do texto visível:* percorre o HTML com o `html.parser` da biblioteca padrão e lista, para elementos com texto próprio (`h1–h6`, `p`, `a`, `button`, `li`, `label`, `span`, `td`, `title`, `meta[content]`), a tag, até 80 caracteres do texto e o deslocamento. Ignora `script`, `style`, `svg` e URIs `data:`. Serve para o modelo se orientar quando a instrução descreve o alvo ("o título principal") em vez de citá-lo.
   - *Trechos do código-fonte:* para os termos da instrução, janelas do **HTML original** de cerca de 300 caracteres de cada lado de cada ocorrência, fundidas quando se sobrepõem. O texto é copiado do arquivo sem reescrita, para o modelo poder usá-lo como `old` literal.
3. **Termos da instrução.** Primeiro as frases entre aspas; depois palavras de 4 ou mais letras fora de uma lista curta de palavras vazias do português ("para", "acrescente", "título"…); comparação sem caixa e sem acento (normalização NFKD). As palavras de uma frase entre aspas também viram termos (peso 1), porque o código-fonte pode ter uma tag ou quebra de linha no meio da frase (`Multa <b>injusta</b>`), caso em que a frase inteira não casa. Pontuação por soma dos pesos dos termos distintos na janela.
4. **Orçamento fixo.** Teto total de caracteres de arquivos por chamada (padrão 24 000, `LLM_FILE_CONTEXT_CHARS`, tamanho medido em JSON): até 25% para o começo de cada arquivo (1 500 caracteres, para dar contexto de estilos), até 45% para os trechos (no máximo 12) e o restante para o mapa. Sem nenhum termo útil, o mapa de texto ocupa quase tudo. Isso troca o limite antigo de 12 000 por arquivo, sem teto total, por um teto total.
5. **Texto sem tags.** O texto visível pode ser interrompido por tags (`Multa <b>injusta</b>`). Como o `old` precisa ser literal, os trechos de código-fonte carregam o marcado original e o modelo é instruído a copiar dele, não do mapa.
6. **Unicidade na edição.** `replace_in_uploaded_file` conta as ocorrências de `old`: 0 → "não encontrado", 1 → aplica, mais de 1 → recusa com `code: "not_understood"`. O prompt do sistema passa a pedir contexto suficiente para o trecho ser único. A regra vale também para o interpretador determinístico, que já exigia um único arquivo, mas não uma única ocorrência. Quando o determinístico recusa por ambiguidade e a IA está ligada, a IA é consultada em seguida (já era assim para qualquer recusa) e recebe os trechos para incluir contexto.
7. **`noop` vira `not_understood`.** Hoje `noop` do modelo gera `CustomizationError` sem código (vira `invalid`), e o painel não mostra os exemplos. Com o código `not_understood`, vale a regra existente de não consumir a cota. A mensagem exibida é fixa e orienta a citar o texto exato; a explicação do modelo não é repassada nem gravada, porque pode citar trechos do site. A troca vale só para sites de upload: nos de template o `noop` continua mostrando a explicação do modelo, que ali fala de itens do catálogo.
8. **Privacidade.** O conteúdo enviado ao provedor continua sendo o do próprio site do dono, agora recortado. O corpo de `<script>` embutido e as URIs `data:` em base64 deixam de ser enviados, nem no começo do arquivo, nem nos trechos, nem no mapa (o texto de `<style>` continua elegível aos trechos, porque editar estilos é um uso central). Isso reduz a chance de o prompt carregar chaves de terceiros colocadas no HTML e evita casar palavras dentro de imagens em base64, o que aconteceu no teste com o `Desmultado.html`.

## Risks / Trade-offs

- A recuperação por palavras pode não achar o alvo quando a instrução o descreve sem citá-lo ("o botão verde de baixo"). Nesse caso o mapa de texto é a única ajuda, e o resultado pode ser um `not_understood`. É melhor que errar o lugar.
- Janelas de 300 caracteres de HTML minificado podem ficar pouco legíveis; o limite de trechos evita que isso estoure o custo.
- Páginas com muito texto repetido ("Saiba mais") geram recusas por ambiguidade. É o comportamento desejado; a mensagem pede mais contexto.
- O contexto passa a variar com a instrução, então o custo por chamada deixa de ser constante por site, mas continua limitado pelo teto.

## Migration Plan

Sem migração. Entra pelo deploy automático. Reverter é voltar o release. `LLM_FILE_CONTEXT_CHARS` permite ajustar o teto sem novo deploy.

## Open Questions

- *(resolvida)* O teto padrão de 24 000 caracteres basta? Medido em produção: o maior site de upload real (369 KB) usa 7 905 caracteres, e os outros dois (2,9 KB) cabem inteiros. Mantido. A amostra é de três sites; se aparecer um site com muitas páginas grandes, o teto se ajusta por `LLM_FILE_CONTEXT_CHARS` sem novo deploy.
