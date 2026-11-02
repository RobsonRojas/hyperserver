## 1. Rótulo e descritor

- [x] 1.1 Em `ai-landing-engine/content_api.py`, trocar o rótulo de `site.header.color` para "Cor do cabeçalho" (sem o exemplo de código)
- [x] 1.2 Atualizar os testes do engine que dependem do rótulo do descritor, se houver

## 2. Seletor de cor no painel

- [x] 2.1 Em `admin-panel/index.html`, escolher o controle do bloco "Configuração" por `f.type`: `color` desenha `<input type="color">`, os demais mantêm o campo de texto
- [x] 2.2 Criar a função de exibição que converte `#rgb` e nomes de cor em `#rrggbb`, com `#1e3a8a` como padrão para valor vazio ou inválido, sem alterar o modelo
- [x] 2.3 Ligar o seletor ao modelo (`setByPath` e `clearError`) e mostrar o código escolhido ao lado, como texto somente leitura
- [x] 2.4 Manter rótulo associado (`for`/`id`), foco visível e `aria-invalid` como nos outros campos

## 3. Testes

- [x] 3.1 Atualizar `tests/browser/content_editor_check.mjs` para o novo rótulo e para definir o valor do seletor de cor
- [x] 3.2 Caso: abrir o editor de um site com cor `#abc` mostra o seletor com essa cor e não marca o formulário como alterado
- [x] 3.3 Caso: escolher uma cor, salvar e conferir que o site persiste `#rrggbb` e a pré-visualização usa a cor
- [x] 3.4 Rodar `tests/browser/run.sh` e `python3 -m unittest discover -s ai-landing-engine/tests`

## 4. Release

- [ ] 4.1 Fazer o deploy e validar no navegador em `https://usuario.ideiasemacao.com.br` (abrir editor, escolher cor, salvar)
