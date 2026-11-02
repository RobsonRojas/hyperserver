## Why

O painel carrega o Tailwind de desenvolvimento (`cdn.tailwindcss.com`, que a própria documentação desaconselha em produção) e o Vue por `unpkg.com/vue@3`, sem versão fixa. Uma versão nova ou um CDN comprometido muda o painel de todos os usuários, o painel não abre se o CDN cair, e a CSP do painel precisa permitir `unsafe-eval` por causa da compilação de templates em tempo de execução.

## What Changes

- Fixar a versão do Vue e servir os arquivos pela própria plataforma, com compressão e cache longo por hash.
- Gerar o CSS do Tailwind em build (somente as classes usadas) e servi-lo localmente.
- Pré-compilar os templates do painel para remover `unsafe-eval` e os hosts de CDN da CSP do painel.

## Capabilities

### New Capabilities

- `panel-asset-delivery`: Entrega os ativos do painel de forma fixa, local e compatível com uma CSP estrita.

### Modified Capabilities

(nenhuma)

## Impact

- `admin-panel/` (build), `edge-host/src/api.h` (CSP do painel), `Dockerfile`, CI, `ops/setup-and-deploy.sh`.
