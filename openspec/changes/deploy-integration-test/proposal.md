## Why

Após a criação do script de deploy (`deploy.sh`), é necessário verificar na prática se o fluxo de deploy e o servidor Edge Host conseguem servir arquivos estáticos corretamente. Esse teste end-to-end de integração garantirá que nossa solução de hospedagem funciona como esperado.

## What Changes

- Criação de 5 páginas HTML de teste com recursos CSS e JS associados.
- Execução do script `deploy.sh` para implantar a aplicação.
- Script de validação para fazer requisições HTTP e verificar se as 5 páginas estão sendo servidas com os status e conteúdos corretos pelo Edge Host.

## Capabilities

### New Capabilities

Nenhuma.

### Modified Capabilities

Nenhuma.

## Impact

Isso afeta apenas a suíte de testes do projeto e nos dá confiança de que o Edge Host implementado anteriormente está funcionando conforme as especificações em um cenário de implantação real.
