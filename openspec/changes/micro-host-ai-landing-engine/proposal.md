## Why

O sistema requer uma solução de hospedagem de altíssima densidade em nós de baixo custo (1 vCPU, 1024 MB RAM) com capacidade para suportar mais de 1.000 domínios simultâneos, aliado a um motor de geração de landing pages via IA. O objetivo é reduzir o custo de hospedagem ao extremo (consumo alvo < 40 MB RSS em repouso) e oferecer geração automatizada de sites baseada em IA de forma segura e rápida.

## What Changes

- Criação do **Micro-Host Edge**: Um servidor HTTP(S) multi-tenant desenhado com arquitetura Master-Worker, garantindo isolamento de falhas, baixo consumo de memória, roteamento SNI dinâmico e entrega estática "zero-copy".
- Criação do **AI Landing Engine**: Pipeline de geração via LLM executado externamente, com validação estrita de JSON Schema, gerando assets puramente estáticos e injetando metadados SEO otimizados.
- Implementação de um protocolo de deploy atômico entre o Engine de IA e o Host.
- Criação de scripts de teste automatizados integrados para demonstrar o MVP do sistema de ponta a ponta.

## Capabilities

### New Capabilities

- `edge-host`: O servidor web supervisor/worker otimizado, responsável pelo SNI, TLS dinâmico, roteamento O(1), e entrega "zero-copy".
- `ai-landing-engine`: O pipeline externo que orquestra as requisições para a LLM, compila HTML/CSS atômico baseado em JSON schema, e executa o deploy no host.

### Modified Capabilities

- 

## Impact

Esta implementação estabelecerá a base arquitetural para a geração e hospedagem de landing pages automatizadas, definindo protocolos de comunicação mTLS para deploy e o schema de armazenamento no host, sem dependências de frameworks pesados no edge.
