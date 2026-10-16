## Context

Queremos validar que nosso script de deploy funciona de ponta a ponta sem depender do processamento de IA, testando apenas a compilação, cópia, e que os arquivos resultantes são servidos no Edge Host.

## Goals / Non-Goals

**Goals:**
- Prover um script `test_deploy_integration.sh` que gera 5 sites de teste (HTML, CSS, JS).
- Executar `deploy.sh`.
- Verificar se os arquivos são servidos via `curl`.

**Non-Goals:**
- Chamar a API do AI Landing Engine (o teste injetará arquivos diretamente para isolar a responsabilidade de roteamento/deploy).

## Decisions

- **Geração de arquivos estáticos local**: Para simular as 5 páginas, criaremos uma pasta temporária com os domínios mapeados e populados com arquivos `index.html`, `style.css`, `app.js`.
- **Validação com Curl**: O script fará um HTTP GET apontando o cabeçalho `Host:` para os domínios de teste e verificará se o status HTTP 200 é retornado.

## Risks / Trade-offs

- **Conflito de Porta**: O teste assume que a porta do servidor está disponível. Se houver falhas, pode ser necessário matar instâncias antigas antes de iniciar.
