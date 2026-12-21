## 1. Localização

- [x] 1.1 Módulo `site_locate.py` (stdlib): normalização sem caixa e sem acento, extração de termos da instrução (aspas primeiro, palavras vazias do português fora)
- [x] 1.2 Mapa do texto visível com `html.parser`: elementos com texto, deslocamento, sem `script`/`style`/`svg`/`data:`
- [x] 1.3 Trechos do código-fonte original em volta das ocorrências, fundidos e ordenados por relevância, no máximo 12
- [x] 1.4 Orçamento total de caracteres (`LLM_FILE_CONTEXT_CHARS`, padrão 24 000) dividido entre mapa e trechos
- [x] 1.5 Testes: página sintética de 400 KB com o alvo depois dos 12 000 primeiros caracteres; acento e caixa; script e style excluídos; teto respeitado; instrução sem termos úteis

## 2. Integração com o agente

- [x] 2.1 `build_inventory` (site de upload) passa a usar a localização em vez do corte de 12 000; recebe a instrução
- [x] 2.2 Prompt do sistema: copiar `old` do código-fonte, incluir contexto para o trecho ser único
- [x] 2.3 Conferir a interação com `prompt_compression` (os trechos sobrevivem à compressão)
- [x] 2.4 `replace_in_uploaded_file`: recusar mais de uma ocorrência (`not_understood`, nada alterado); teste com trecho repetido
- [x] 2.5 `noop` do modelo e "não encontrado" viram `code: "not_understood"` com mensagem fixa que orienta a citar o texto; a explicação do modelo não é repassada nem gravada
- [x] 2.6 Testes do agente com o modelo simulado: edição além dos 12 000 caracteres, trecho ambíguo, texto inexistente

## 3. Verificação

- [x] 3.1 Teste com o `Desmultado.html` real (título em 32 726): o contexto montado contém o título e cabe no teto
- [x] 3.2 Rodar as suítes do engine, do edge e a verificação de navegador do agente; ctest e rastreabilidade
- [x] 3.3 Em produção, no site de teste `desmultado-teste-u2`: a instrução do título editou de fato (`replace_in_file`, `claude-haiku-4-5`, 5 190 tokens de entrada contra 14 062 antes, cerca de US$ 0,006); a edição foi desfeita pelo próprio agente e o título voltou ao original. Texto inexistente respondeu `not_understood`. Texto repetido respondeu "não encontrei" em vez de "aparece N vezes": a IA, consultada depois do erro específico, o sobrescrevia com o texto genérico; corrigido junto (o erro específico prevalece quando a IA só responde `noop`)
- [x] 3.4 Medir o contexto montado em sites de upload reais e ajustar o teto padrão se 24 000 não bastar (os dois sites de upload reais do servidor têm 2,9 KB e cabem inteiros em 2 756 caracteres; o único grande, o Desmultado de 369 KB, usa 7 905 dos 24 000. Teto mantido em 24 000; amostra de três sites)
