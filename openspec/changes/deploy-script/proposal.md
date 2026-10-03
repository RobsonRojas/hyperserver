## Why

A aplicação possui um Edge Host e um AI Landing Engine, bem como scripts de teste ponta a ponta. No entanto, não temos um script formalizado de deploy em produção ou staging para empacotar a aplicação, enviá-la para os nós e orquestrar a troca sem downtime (como o restart do worker com a nova versão compilada ou rodando o pipeline AI em nuvem). Automatizar o deploy previne falhas humanas e melhora a frequência de entregas.

## What Changes

- Criação de um script bash ou Makefile dedicado para automatização de deploy da solução (compilação do Edge Host em modo release e setup do ambiente virtual/cópia de arquivos para produção).
- Ajustes necessários nos binários ou estruturas de pastas, visando a padronização do ambiente produtivo.

## Capabilities

### New Capabilities

- `deploy-tooling`: Ferramental de orquestração de deploys para ambientes de produção.

### Modified Capabilities


## Impact

Impacta apenas o fluxo de operação (DevOps) do projeto, reduzindo a carga cognitiva e melhorando a segurança dos deploys dos servidores na nuvem.
