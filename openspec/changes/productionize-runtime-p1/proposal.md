# Proposal: productionize-runtime-p1

## Why

O runtime ainda não é reprodutível nem previsível sob carga: não há container (T3), o edge serve todo o conteúdo sem compressão, `ETag` ou `Cache-Control` (T6), o rate limit é por worker e vale ~4× o configurado (S6), a geração de site roda `popen()` síncrono dentro do worker e bloqueia a fila (T7), as métricas não têm latência nem dimensão por domínio (T4) e não existe teste unitário C++ nem verificação de aderência spec↔código (T9/T8). Esses itens são P1 da análise e precisam entrar antes de escalar vendas ou tráfego.

## What Changes

- **Empacotamento container-first (T3)**: `Dockerfile` multi-stage (build C++ → runtime mínimo), `docker-compose.yml` com edge + terminador TLS + volumes de dados e certificados, execução non-root, healthcheck, versões pinadas e nenhum segredo na imagem.
- **Entrega estática com compressão e cache (T6)**: geração de variantes `.gz`/`.br` no build da engine, negociação por `Accept-Encoding` com `Vary`, `ETag` forte, `If-None-Match` → `304`, e política de `Cache-Control` (HTML curto/revalidável; assets com hash, imutáveis).
- **Rate limit global (S6)**: contadores em memória compartilhada do master, visíveis e atômicos entre os 4 workers, preservando a granularidade por cliente/operação.
- **Geração assíncrona (T7)**: fila interna de jobs de geração/re-render com estados (`queued`, `running`, `succeeded`, `failed`), endpoint de status, concorrência limitada, retry com backoff e idempotência por site+versão; requisição HTTP não executa mais a engine de forma síncrona.
- **Métricas de latência e por domínio (P1.6)**: histogramas/percentis p50/p95/p99, contadores por domínio e por status, além das métricas básicas já especificadas.
- **Qualidade de engenharia (T9/T8)**: alvo de testes unitários C++ (parser, `safe_join`, HMAC, roteamento) rodando no CI com gate de cobertura mínima; checklist de auditoria spec↔código no Definition of Done e correção das menções obsoletas (SNI/LLM).
- **BREAKING (menor)**: a rota de geração deixa de responder com o site já renderizado de forma síncrona; passa a responder com o job e o cliente acompanha o status.

## Capabilities

### New Capabilities

- `container-delivery`: build reprodutível em imagem multi-stage, composição edge + terminador, volumes persistentes, execução non-root e healthcheck.
- `site-generation-jobs`: fila de geração/re-render assíncrona com estados, idempotência, retry e endpoint de acompanhamento.
- `engineering-quality`: testes unitários C++ no CI com gate de cobertura e verificação de aderência entre specs e código no Definition of Done.

### Modified Capabilities

- `edge-host`: a entrega estática deixa de servir sempre o arquivo plano e passa a negociar variantes pré-comprimidas, `ETag` e cache.
- `edge-request-guard`: o rate limiting passa a ser compartilhado entre workers, com limite efetivo igual ao configurado.
- `observability`: métricas passam a incluir percentis de latência e dimensão por domínio, além dos contadores básicos.

## Impact

- **Código**: `edge-host/src/main.cpp` e `routes.h` (negociação, condicionais, job API), `api.h` (rate limit compartilhado), `ai-landing-engine` (pré-compressão, fila), novo módulo de jobs e testes C++.
- **Infra**: `Dockerfile`, `docker-compose.yml`, ajustes no `ops/Caddyfile`, volumes para banco, sites e certificados.
- **CI**: novo target C++ (`ctest`) com cobertura, job de build da imagem e checagem de que a imagem sobe e responde `/healthz`.
- **Operação**: deploy passa a ser por imagem versionada; migração documentada do deploy nativo/systemd.
- **Compatibilidade**: sites existentes continuam servidos sem pré-compressão até o próximo re-render; clientes que não enviam `Accept-Encoding` recebem o arquivo plano.
