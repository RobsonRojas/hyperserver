# Proposal: plan-scale-out

## Why

O design atual é single-node por construção: SQLite local, output em diretório local, mutex in-process e 4 workers fixos (T1). Isso não é um problema imediato — é uma vantagem de custo — mas sem teto documentado e sem caminho de migração a primeira onda de crescimento vira uma reescrita de emergência. A análise pede (P2.6) documentar o teto de capacidade e planejar a saída para storage compartilhado, banco externo e múltiplos nós **antes** de precisar dela, mantendo o modelo estático de baixo custo.

## What Changes

- **Teto de capacidade documentado e medido**: benchmark de sites/requisições por VPS, limites operacionais (sites, QPS, espaço, conexões), sintomas de saturação e degradação graciosa; alertas nos limiares.
- **Metadados em banco externo**: migração do SQLite para um banco gerenciado (Postgres) com camada de acesso compatível e migrações versionadas; SQLite permanece suportado em instalação single-node.
- **Output de sites em object storage**: sites publicados em storage S3-compatível com cache local e invalidação, servidos por qualquer nó; o swap atômico do deploy passa a publicar uma nova versão/prefixo e trocar o ponteiro.
- **Coordenação distribuída**: locks por site/domínio e rate limit compartilhado entre nós (substituindo mutex in-process), com fencing para evitar dois deploys concorrentes.
- **Nós stateless atrás de balanceamento**: qualquer nó atende qualquer Host; sessão/estado não depende do processo local; health check e drenagem de nó.
- **Migração e rollback**: caminho online do single-node para o cluster, com dual-read/verificação, e rollback para o modo local.
- **BREAKING**: nenhum para o usuário final; a instalação single-node continua suportada e é o default de desenvolvimento.

## Capabilities

### New Capabilities

- `capacity-planning`: teto de capacidade medido e documentado por nó, limiares de saturação, alertas e comportamento de degradação graciosa.
- `horizontal-scaling`: metadados em banco externo, output em object storage, coordenação distribuída, nós stateless e migração/rollback entre modos.

### Modified Capabilities

- `app-data-storage`: o armazenamento deixa de ser exclusivamente SQLite local e passa a suportar um banco externo com o mesmo contrato de migrações.
- `site-rendering`: o output gerado passa a poder ser publicado em storage compartilhado versionado, além do diretório local.

## Impact

- **Código**: camada de persistência abstrata, cliente S3-compatível, locks distribuídos, resolução de site por metadados/versão e cache local.
- **Infra**: banco gerenciado, bucket/object storage, balanceador e múltiplas VPS; compose/K8s conforme o modo.
- **Deploy**: publicação versionada no storage e troca de ponteiro atômica; rollback por versão anterior.
- **Observabilidade**: métricas de saturação, latência de storage, cache hit ratio e coerência entre nós.
- **Custo**: objetivo explícito de manter o custo marginal por site próximo do atual; o modo cluster é opt-in.
