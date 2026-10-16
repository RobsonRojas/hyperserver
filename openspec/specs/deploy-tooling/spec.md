# deploy-tooling Specification

## Purpose
Ferramental de orquestração de deploys para ambientes de produção. Garante um deploy idempotente, seguro e padronizado.
## Requirements
### Requirement: Compilação otimizada do Host
O sistema SHALL compilar o servidor Edge em modo release (ou com otimizações habilitadas) durante o processo de deploy, prevenindo a implantação de artefatos de debug em produção.

#### Scenario: Execução do script de deploy
- **WHEN** o administrador executar o script de deploy
- **THEN** o script aciona a compilação garantindo que as flags de otimização de produção estejam presentes.

### Requirement: Atualização sem downtime (Zero Downtime Deploy)
O sistema SHALL trocar a versão atual do servidor e da engine por uma nova sem interromper as requisições ativas.

#### Scenario: Atualização atômica dos binários
- **WHEN** os novos artefatos forem compilados e testados com sucesso
- **THEN** o script faz a troca (via symlink ou swap de processo) assegurando que não ocorra recusa de conexão durante a migração.

