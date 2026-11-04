## MODIFIED Requirements

### Requirement: Atualização sem downtime (Zero Downtime Deploy)
O sistema SHALL trocar a versão atual do servidor e da engine por uma nova sem interromper as requisições ativas. Quando o banco for o Postgres, o deploy SHALL verificar a saúde do banco e aplicar o esquema pendente em um passo único e idempotente, sob lock global, antes de trocar o tráfego para a nova versão; se esse passo falhar, a versão anterior SHALL continuar servindo.

#### Scenario: Atualização atômica dos binários
- **WHEN** os novos artefatos forem compilados e testados com sucesso
- **THEN** o script faz a troca (via symlink ou swap de processo) assegurando que não ocorra recusa de conexão durante a migração.

#### Scenario: Esquema aplicado antes da troca
- **WHEN** o deploy inclui uma migração de esquema
- **THEN** a migração é aplicada uma vez, sob lock, antes de a nova versão receber tráfego, e a versão anterior continua compatível durante a troca

#### Scenario: Falha no passo do banco
- **WHEN** o passo do esquema falha ou o Postgres não responde
- **THEN** o deploy aborta, a versão anterior continua servindo e o motivo é registrado

#### Scenario: Reexecução é inofensiva
- **WHEN** o deploy é executado de novo sem mudanças
- **THEN** nada é alterado e o serviço permanece saudável

### Requirement: Compilação otimizada do Host
O sistema SHALL compilar o servidor Edge em modo release (ou com otimizações habilitadas) durante o processo de deploy, prevenindo a implantação de artefatos de debug em produção.

#### Scenario: Execução do script de deploy
- **WHEN** o administrador executar o script de deploy
- **THEN** o script aciona a compilação garantindo que as flags de otimização de produção estejam presentes.
