## 1. Correção do roteamento

- [x] 1.1 Em `admin-panel/index.html`, no roteador `route()`, tratar o caminho `sites/create` como a view `create` (carregando os templates), mantendo `create` e os demais caminhos inalterados
- [x] 1.2 Conferir que o link "Criar site" da lista e o da mensagem vazia continuam apontando para `#/sites/create`

## 2. Verificação

- [x] 2.1 Teste manual no navegador: logado sem sites, clicar em "Criar site" na lista e na mensagem vazia abre o formulário de template
- [x] 2.2 Teste manual: abrir `#/sites/create` e `#/create` diretamente abrem o formulário
- [x] 2.3 Regressão: `#/sites` mostra a lista e `#/site/<dominio>` abre a tela do site
- [x] 2.4 Criar um site pelo formulário e confirmar que ele aparece em "Meus sites"
