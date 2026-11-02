## Why

No servidor de produção (Ubuntu com Python 3.14), clicar em "criar site" falha com `failed to instantiate template ... ModuleNotFoundError: No module named 'compression._common'; 'compression' is not a package`. O Python 3.14 trouxe um pacote `compression` na biblioteca padrão (PEP 784) e o `gzip` passou a importar `compression._common`. O nosso `ai-landing-engine/compression.py` fica antes no `sys.path` (o `site_render.py` roda a partir do diretório do engine) e encobre o pacote da biblioteca padrão, então o `import gzip` quebra e o renderizador não sobe. O deploy passou no `verify` porque ele só checa `/healthz`, que não executa o engine. A CI e o Dockerfile usam Python 3.12, onde o problema não aparece.

## What Changes

- Renomear `ai-landing-engine/compression.py` para um nome que não colida com a biblioteca padrão (`site_compression.py`) e atualizar os imports em `site_render.py` e nos testes (`test_compression.py`, que passa a se chamar `test_site_compression.py`).
- Adicionar um teste que falha se qualquer módulo do engine tiver o mesmo nome de um módulo da biblioteca padrão, para evitar a mesma classe de erro com outros nomes e versões futuras do Python.
- Incluir no `ops/setup-and-deploy.sh verify` uma checagem que executa o renderizador da release ativa (`site_render.py list`), para o deploy não ser dado como saudável com o engine quebrado.
- Rodar a suíte do engine também em Python 3.14 na CI.
- Sem **BREAKING**: o comportamento visível (arquivos `.gz` e `.br` ao lado dos textuais) não muda; só o nome do módulo interno.

## Capabilities

### New Capabilities

Nenhuma.

### Modified Capabilities

- `site-rendering`: o renderizador passa a ter de funcionar nas versões suportadas do Python, incluindo a 3.14, sem módulos próprios que encubram a biblioteca padrão.

## Impact

- `ai-landing-engine/compression.py` (renomeado), `ai-landing-engine/site_render.py` e `ai-landing-engine/tests/test_compression.py`.
- Referências ao nome antigo em comentários e docs: `edge-host/CMakeLists.txt`, `edge-host/src/main.cpp` e a docstring do próprio módulo.
- `ops/setup-and-deploy.sh` (verify) e `ops/DEPLOY.md`.
- Workflow de CI (`.github/workflows/ci.yml`): matriz com Python 3.12 e 3.14.
