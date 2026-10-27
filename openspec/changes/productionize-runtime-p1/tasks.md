# Tasks: productionize-runtime-p1

## 1. Módulos puros e testes C++

- [ ] 1.1 Extrair `edge-host/src/core/` com parser HTTP, confinamento de path, HMAC e roteamento sem dependência de socket
- [ ] 1.2 Adicionar doctest (header único) e alvo `ctest` no CMake cobrindo parser (CRLF/LF, headers duplicados, malformado), traversal, HMAC e matching de rota
- [x] 1.3 Integrar `ctest` ao CI existente e publicar relatório de falhas
- [x] 1.4 Adicionar medição de cobertura (`gcovr`) com gate inicial de 60% de linha nos módulos core e ratchet documentado
- [x] 1.5 Criar `docs/traceability.md` e script de CI que exige entrada para cada requirement alterado; documentar no Definition of Done
- [x] 1.6 Corrigir menções obsoletas de spec (SNI/TLS nativo e LLM no engine) e registrar a checagem no processo de release

## 2. Compressão, ETag e cache

- [x] 2.1 Gerar variantes `.gz` (zlib) e `.br` (brotli) no render para textuais > 1 KB e limpar variantes órfãs
- [x] 2.2 Implementar negociação de `Accept-Encoding` com q-values, `Vary: Accept-Encoding` e fallback para o arquivo plano
- [x] 2.3 Emitir `ETag` forte por variante e responder `304` a `If-None-Match` correspondente
- [x] 2.4 Aplicar política de `Cache-Control` por tipo (HTML revalidável, asset com hash imutável, demais curto)
- [x] 2.5 Flag `COMPRESSION_ENABLED` e job de re-render dos sites existentes para gerar variantes
- [x] 2.6 Testes: brotli preferido sobre gzip, fallback sem encoding, 304 com ETag, novo ETag após re-render, cache headers corretos

## 3. Rate limit global

- [ ] 3.1 Criar segmento compartilhado no master com tabela hash de contadores atômicos e janela deslizante
- [ ] 3.2 Migrar `api.h` para consultar/atualizar o contador compartilhado preservando granularidade por cliente e operação
- [ ] 3.3 Implementar expiração por clock sweep e limite de memória configurável
- [ ] 3.4 Flag `RATE_LIMIT_GLOBAL` para rollback e telemetria de rejeições
- [ ] 3.5 Testes: limite não multiplica por worker, reset de janela visível a todos, contadores isolados por cliente e sobrevivência a respawn de worker

## 4. Geração assíncrona

- [ ] 4.1 Migração da tabela `generation_jobs` com estados, tentativas, chave de idempotência, release e timestamps
- [ ] 4.2 Endpoints de enfileirar geração/re-render (`202` + `Location`) e consultar status com checagem de dono/admin
- [ ] 4.3 Implementar runner supervisionado pelo master com claim transacional, lease, backoff e limite de concorrência
- [ ] 4.4 Implementar coalescência por site/versão e supersessão de job antigo
- [ ] 4.5 Publicar release de forma atômica apenas no sucesso e manter o release anterior em falha
- [ ] 4.6 Backpressure com `JOB_QUEUE_MAX` → `503` + `Retry-After`, métricas de fila e flag `ASYNC_GENERATION` de rollback
- [ ] 4.7 Testes: retorno imediato com job id, transição de estados, duplicata coalescida, falha mantém release, retry limitado e fila cheia

## 5. Métricas de latência e domínio

- [ ] 5.1 Adicionar histograma de latência por buckets fixos no segmento compartilhado
- [ ] 5.2 Adicionar contadores por host (máx. 1024 + `_other`) e por status, ignorando hosts inválidos
- [ ] 5.3 Expor percentis p50/p95/p99 e contadores no `/metrics`, com opção de formato Prometheus
- [ ] 5.4 Testes: percentis dentro da faixa observada, separação por host/status, agregação de host desconhecido e cardinalidade limitada

## 6. Empacotamento container

- [ ] 6.1 Criar `Dockerfile` multi-stage (build Release → runtime slim) com usuário non-root, `HEALTHCHECK`, `tini` e versões pinadas
- [ ] 6.2 Criar `docker-compose.yml` com edge, Caddy, rede interna e volumes de dados/sites/certs/logs
- [ ] 6.3 Ajustar Caddyfile para o serviço `edge` e garantir que portas internas não sejam publicadas
- [ ] 6.4 Implementar versionamento por tag imutável e documentar rollback por referência de imagem
- [ ] 6.5 CI: build da imagem, subida com SQLite temporário, smoke test de `/healthz` e de site estático
- [ ] 6.6 `.dockerignore`, documentação de migração systemd → compose e convivência dos dois modos

## 7. Validação final

- [ ] 7.1 Rodar suíte completa (C++ + Python E2E + engine) e o eval do customizador no CI
- [ ] 7.2 Benchmark simples de serving antes/depois (bytes, latência, CPU) e registrar no `docs/traceability.md`/README
- [ ] 7.3 Validar flags de rollback (`COMPRESSION_ENABLED`, `RATE_LIMIT_GLOBAL`, `ASYNC_GENERATION`) em staging
- [ ] 7.4 Atualizar README e `.env.example` com as novas variáveis e o caminho container-first
