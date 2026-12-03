## 1. Engine

- [x] 1.1 Criar `NoEmbeddedData` em `site_render.py` e levantá-la em `extract_data` no lugar do `ValueError` genérico (manter a mensagem, mantendo compatibilidade com quem captura `ValueError`)
- [x] 1.2 Em `content_api.py`, mapear `NoEmbeddedData` para código de saída 3 e `{"error": "no-structured-content"}`; manter `erro interno` para o resto
- [x] 1.3 Testes do engine: página sem dados embutidos → código 3; outra falha → `erro interno` sem detalhes

## 2. Edge

- [x] 2.1 `handle_content_get` e `handle_content_put`: responder 409 com mensagem fixa quando `customization_mode` é `uploaded-static` (sem chamar o engine) e quando o engine sai com código 3
- [x] 2.2 Testes de integração: 409 em site de upload (GET e PUT, arquivos intactos), 200 em site de template, 500 genérico para falha real

## 3. Painel

- [x] 3.1 Lista "Meus sites": mostrar "Editar conteúdo" só quando `customization_mode === 'template'` e "Editar com IA" nos demais
- [x] 3.2 Rota `#/editor/<domínio>`: tratar 409 com explicação e link para a edição por IA, sem faixa de erro
- [x] 3.3 Teste com Chrome driver: lista e rota do editor de um site de upload; recompilar o CSS se surgirem classes novas (`build.sh --check`)

## 4. Verificação

- [x] 4.1 Rodar as suítes afetadas e o ctest; conferir que o teste do edge falha sem a correção
- [ ] 4.2 Após o deploy, abrir `desmultado-teste-u2` em produção e confirmar que não há erro
