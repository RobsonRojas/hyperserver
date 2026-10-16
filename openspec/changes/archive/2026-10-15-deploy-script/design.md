## Context

Conforme detalhado no `proposal.md`, necessitamos de um fluxo confiável para implantar as versões atualizadas do Edge Host e da AI Landing Engine. 

## Goals / Non-Goals

**Goals:**
- Prover um script `deploy.sh` que compila o Edge Host em modo release.
- Prover uma forma de executar as migrações/cópias da AI Landing Engine.
- Reiniciar os processos sem causar falhas de conexão para o usuário final (utilizando recursos como symlink atômico e graceful restart dos workers/master que implementamos na change anterior).

**Non-Goals:**
- Deploy multiregião ou orquestração via Kubernetes. Nosso alvo são nós isolados e simples (1 vCPU, 1 GB RAM).
- Integração contínua completa (pipeline remoto). O foco atual é apenas o script que executa a implantação.

## Decisions

1. **Uso de shell script simples (`bash`) em vez de ferramentas como Ansible/Chef**:
   - *Rationale*: A aplicação é enxuta, rodando em um micro-host. A sobrecarga de ferramentas complexas é desnecessária no MVP.
   - *Alternativas consideradas*: Ansible (demanda configuração de SSH e inventário, excessivo por agora), Make (usado para compilar, mas bash oferece melhor orquestração e legibilidade para etapas sequenciais de infraestrutura).

2. **Zero Downtime com Restart Assíncrono**:
   - *Rationale*: O C++ Master suporta matar workers (`kill`) e o `sigaltstack` deles garante o encerramento suave (`_exit(139)`). O novo executável pode ser substituído atomicamente no disco usando a chamada C que já escrevemos, ou podemos simplesmente compilar em `/tmp/novo-binario`, rodar, fechar o antigo e fazer o novo assumir a porta com `SO_REUSEPORT`, mas como o master-worker já existe, um swap via `mv` ou `ln -sfn` seguido do restart gerenciado é o suficiente.

## Risks / Trade-offs

- **Falha na compilação**: O script precisa parar (`set -e`) se a compilação via CMake do host falhar, abortando o deploy antes de mexer nos binários de produção.
- **Downtime momentâneo se o Master não reiniciar rápido**: Se não utilizarmos SO_REUSEPORT, pode haver micro-segundos sem socket escutando. Mitigação: usar a própria arquitetura do master-worker para segurar a porta.
