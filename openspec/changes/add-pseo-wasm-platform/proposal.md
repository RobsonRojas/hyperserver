## Why

Landing pages hiper-locais (serviço × cidade × bairro) exigem milhares de páginas por nicho. O motor atual (Python + edge-host) serve cada site como arquivos e não foi desenhado para densidade de milhares de páginas por VPS de 1 vCPU / 1 GB. Um módulo de SEO programático com páginas pré-compiladas em WebAssembly (AOT) permite alta densidade, TTFB mínimo e isolamento por tenant, sem depender de APIs externas de mapas.

## What Changes

- Novo banco geográfico local `pseo_geo.db` (SQLite, WAL) com `countries`, `states`, `cities`, `neighborhoods`, populado com IBGE (BR) e GeoNames (global), com índices `idx_cities_slug (state_id, slug)` e `idx_neighborhoods_city (city_id, slug)`.
- Nova CLI em C++20 (`pseo`) para geração em lote: seleção de nicho + escopo geográfico, JOIN local, enriquecimento concorrente por LLM (OpenAI ou Google AI Studio), validação do JSON estruturado.
- Novo pipeline de build: templates HTML/CSS + JSON da IA embutidos no código C++ por macros estáticas, compilados para `.wasm` e depois AOT para `.cwasm` (Wasmtime).
- Novo daemon hospedeiro C++ com Wasmtime: serve requisições por socket Unix, pool LRU de instâncias em RAM, artefatos ociosos via `mmap`, isolamento de memória linear por tenant.
- Integração com o terminador TLS (Caddy): TLS wildcard, extração de tenant/slug e repasse ao daemon por socket Unix.
- Metas a validar por benchmark (não assumidas): 3.000–5.000 páginas ativas em 1 vCPU/1 GB, TTFB em microssegundos no daemon.

## Capabilities

### New Capabilities
- `pseo-geo-database`: base geográfica local IBGE/GeoNames em SQLite WAL com schema e índices definidos.
- `pseo-content-pipeline`: CLI de lote que seleciona alvos, enriquece com LLM, valida e compila páginas para `.cwasm`.
- `pseo-wasm-host`: daemon C++/Wasmtime com roteamento multi-tenant, cache LRU, mmap e sandbox.

### Modified Capabilities
- `tls-termination`: o terminador passa a emitir certificado wildcard e a encaminhar tráfego do domínio pSEO ao daemon por socket Unix, extraindo tenant e slug.

## Impact

- Código novo: `pseo/` (CLI, daemon, templates, scripts de ingestão IBGE/GeoNames); CMake com dependência de Wasmtime C API e wasi-sdk/clang para wasm32.
- Configuração do Caddy (wildcard via DNS-01, `reverse_proxy` para `unix//...`).
- Chaves de API de LLM (OpenAI/Google) e custo por lote; dados de IBGE/GeoNames (licenças: GeoNames CC-BY, atribuição obrigatória).
- Não altera o edge-host nem o motor Python existentes; roda lado a lado.
