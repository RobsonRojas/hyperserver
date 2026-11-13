## Why

Landing pages hiper-locais (serviço × cidade × bairro) exigem milhares de páginas por nicho. O motor atual (Python + edge-host) serve cada site como arquivos e não foi desenhado para densidade de milhares de páginas por VPS de 1 vCPU / 1 GB. Um módulo de SEO programático com páginas pré-geradas, empacotadas por tenant e servidas por mmap, permite alta densidade e TTFB mínimo no servidor, sem depender de APIs externas de mapas. (A versão inicial usava WebAssembly AOT; o benchmark mostrou que para HTML estático ele só custa memória, e a decisão de 2026-11-13 foi servir páginas estáticas. Ver design.md, seção 7.)

## What Changes

- Novo banco geográfico local `pseo_geo.db` (SQLite, WAL) com `countries`, `states`, `cities`, `neighborhoods`, populado com IBGE (BR) e GeoNames (global), com índices `idx_cities_slug (state_id, slug)` e `idx_neighborhoods_city (city_id, slug)`.
- Nova CLI em C++20 (`pseo`) para geração em lote: seleção de nicho + escopo geográfico, JOIN local, enriquecimento concorrente por LLM (Anthropic Claude por padrão; OpenAI ou Google AI Studio como alternativas), validação do JSON estruturado.
- Novo pipeline de build: templates HTML/CSS + JSON da IA renderizados e gravados em um arquivo `.pack` por tenant (HTML e gzip de cada página, índice ordenado, hash em `.meta.json`).
- Novo daemon C++ `pseo-hostd`: serve requisições por socket Unix, pool LRU de packs mapeados com `mmap` por orçamento de bytes, validação de limites do pack antes de servir.
- Integração com o terminador TLS (Caddy): TLS wildcard, extração de tenant/slug e repasse ao daemon por socket Unix.
- Metas a validar por benchmark (não assumidas): 3.000–5.000 páginas ativas em 1 vCPU/1 GB, TTFB em microssegundos no daemon.

## Capabilities

### New Capabilities
- `pseo-geo-database`: base geográfica local IBGE/GeoNames em SQLite WAL com schema e índices definidos.
- `pseo-content-pipeline`: CLI de lote que seleciona alvos, enriquece com LLM, valida e empacota as páginas em `.pack`.
- `pseo-static-host`: daemon C++ com roteamento multi-tenant, pool LRU de packs por `mmap` e validação de artefatos.

### Modified Capabilities
- `tls-termination`: o terminador passa a emitir certificado wildcard e a encaminhar tráfego do domínio pSEO ao daemon por socket Unix, extraindo tenant e slug.

## Impact

- Código novo: `pseo/` (CLI, daemon, templates, scripts de ingestão IBGE/GeoNames); CMake sem dependências externas além do SQLite e nlohmann/json vendorizados e do zlib.
- Configuração do Caddy (wildcard via DNS-01, `reverse_proxy` para `unix//...`).
- Chave de API de LLM (`ANTHROPIC_API_KEY`; teto de custo padrão de US$ 2 por lote) e custo por lote; dados de IBGE/GeoNames (licenças: GeoNames CC-BY, atribuição obrigatória).
- Não altera o edge-host nem o motor Python existentes; roda lado a lado.
