## 1. Renomear o módulo

- [x] 1.1 Renomear `ai-landing-engine/compression.py` para `ai-landing-engine/site_compression.py` com `git mv` e atualizar a docstring e a mensagem de uso
- [x] 1.2 Atualizar `import compression` e as chamadas em `ai-landing-engine/site_render.py`
- [x] 1.3 Renomear `tests/test_compression.py` para `tests/test_site_compression.py` e atualizar os imports
- [x] 1.4 Atualizar as referências em `edge-host/CMakeLists.txt` e no comentário de `edge-host/src/main.cpp`
- [x] 1.5 Buscar no repositório por `compression.py` e `import compression` e confirmar que não sobrou referência ao nome antigo

## 2. Teste de colisão com a biblioteca padrão

- [x] 2.1 Criar `ai-landing-engine/tests/test_no_stdlib_shadowing.py` que compara os módulos `.py` do engine com `sys.stdlib_module_names` e com uma lista fixa de nomes reservados (incluindo `compression`)
- [x] 2.2 Confirmar que o teste falha se `compression.py` for recriado no engine

## 3. Verify do deploy

- [x] 3.1 Em `ops/setup-and-deploy.sh`, adicionar ao `do_verify` a checagem que roda `site_render.py list` da release ativa a partir de um diretório legível pelo usuário `deploy`
- [x] 3.2 Documentar a checagem na seção `verify` de `ops/DEPLOY.md` e a observação de que o rollback para releases anteriores mantém o erro em Python 3.14

## 4. CI

- [x] 4.1 Em `.github/workflows/ci.yml`, rodar a suíte do engine em Python 3.12 e 3.14
- [x] 4.2 Corrigir qualquer outra incompatibilidade com 3.14 que a matriz revelar, ou registrar como tarefa separada (pin `pyyaml==6.0.1` subido para `6.0.3`, a primeira versão com wheel para 3.14; o resultado real depende da primeira execução da matriz na CI)

## 5. Validação e release

- [x] 5.1 Rodar a suíte do engine localmente (`python3 -m unittest discover ai-landing-engine/tests`) e conferir os `.gz` e `.br` gerados
- [ ] 5.2 Fazer o deploy com `ops/setup-and-deploy.sh deploy` e confirmar `verify` sem falhas
- [ ] 5.3 Criar um site pelo botão "criar site" no painel e confirmar que não há erro
