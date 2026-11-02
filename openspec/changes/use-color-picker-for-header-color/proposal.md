## Why

No editor de conteúdo, o campo "Cor do cabeçalho (ex.: #7c3aed)" é uma caixa de texto: o dono do site precisa saber digitar um código hexadecimal. O pedido é que seja um seletor de paleta de cores.

A causa está no painel, não no backend. O descritor do editor já declara o campo como `"type": "color"` (`ai-landing-engine/content_api.py`), mas o painel (`admin-panel/index.html`) desenha todos os campos do bloco "Configuração" como `<input type="text">`, ignorando o tipo. O backend também já valida e normaliza a cor (`site_agent.normalize_color`: aceita `#rrggbb`, `#rgb` e nomes de cor, devolve minúsculas), então nenhuma regra de dados precisa mudar.

## What Changes

- O painel passa a desenhar campos com `type: "color"` como um seletor de cor (`<input type="color">`), em vez de caixa de texto.
- O seletor mostra a cor atual ao abrir, inclusive quando o valor salvo está em forma curta (`#abc`) ou é um nome de cor, convertidos para `#rrggbb` só para exibição.
- O valor escolhido aparece ao lado do seletor, em texto somente leitura, para o dono ver e copiar o código.
- O rótulo do campo deixa de trazer o exemplo de código: "Cor do cabeçalho".
- Escolher uma cor atualiza o modelo e a pré-visualização como qualquer outro campo; o salvar continua enviando o mesmo valor `#rrggbb`.
- Sem **BREAKING**: o formato salvo e a API não mudam; o agente de customização por texto continua aceitando nomes e hexadecimais.

## Capabilities

### New Capabilities

Nenhuma.

### Modified Capabilities

- `site-content-editor`: o requisito de edição estruturada passa a exigir que o campo de cor seja escolhido por seletor de cor, não digitado.

## Impact

- `admin-panel/index.html`: renderização de campos por tipo, com o caso `color`.
- `ai-landing-engine/content_api.py`: rótulo do campo no descritor (sem o exemplo de código).
- `tests/browser/content_editor_check.mjs`: o teste localiza o campo pelo rótulo antigo e digita o valor; precisa usar o novo rótulo e definir o valor do seletor.
- `ai-landing-engine/tests/test_content_api.py`/`test_content_contract.py`: se verificarem o rótulo do descritor.
