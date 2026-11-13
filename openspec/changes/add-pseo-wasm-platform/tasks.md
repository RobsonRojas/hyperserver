## 1. Banco geográfico

- [x] 1.1 Criar schema `pseo_geo.db` (WAL, FKs, índices `idx_cities_slug`, `idx_neighborhoods_city`)
- [x] 1.2 Implementar ingestão idempotente do IBGE (municípios BR) e do GeoNames (demais países)
- [x] 1.3 Implementar normalização de slug e desambiguação dentro do estado
- [x] 1.4 Definir e ingerir a fonte de bairros (Censo/GeoNames) e documentar a cobertura
- [x] 1.5 Testes: idempotência, acentos, slug duplicado, plano de consulta usa o índice

## 2. CLI de conteúdo (C++20)

- [x] 2.1 Esqueleto da CLI `pseo` e CMake (opção `PSEO=ON`, sem afetar o edge-host)
- [x] 2.2 Seleção de alvos por nicho + escopo (país/estado/cidade) com JOIN único
- [x] 2.3 Cliente LLM com interfaces OpenAI e Google AI Studio, concorrência configurável, retry com backoff, teto de custo
- [x] 2.4 Cache em disco por (nicho, localidade, versão do prompt) e retomada de lote
- [x] 2.5 Prompt mestre e JSON schema de saída (FAQs, descrição, dados locais)
- [x] 2.6 Validação: JSON, limites, placeholders, idioma, duplicidade quase-exata entre páginas
- [x] 2.7 Testes com provedor simulado: falha parcial, resposta malformada, retomada, escopo inexistente

## 3. Build Wasm AOT

- [x] 3.1 Template HTML/CSS base de landing page hiper-local, com SEO (title, meta, JSON-LD, canonical)
- [x] 3.2 Gerador que embute HTML/CSS/JSON (pré-comprimidos) em fonte C++ e exporta `handle`
- [x] 3.3 Toolchain wasi-sdk (wasm32, sem WASI) e passo `wasmtime compile` gerando `.cwasm` por tenant
- [x] 3.4 Metadados do artefato (hash de conteúdo, versão do Wasmtime, features de CPU) e build reprodutível
- [x] 3.5 Testes: mesmo input → mesmo hash; artefato abre e devolve a página esperada

## 4. Daemon hospedeiro

- [x] 4.1 Daemon C++ com Wasmtime C API, socket Unix, loop epoll e HTTP/1.1 mínimo
- [x] 4.2 Roteamento por headers de tenant/slug confiáveis; 404 para desconhecidos; rejeitar sem headers
- [x] 4.3 Pool LRU por orçamento de bytes, descarte de ociosos e carga sob demanda por `mmap`
- [x] 4.4 Sandbox: sem WASI, limites de memória e época/combustível; descarte da instância em falha
- [x] 4.5 Verificação de compatibilidade do artefato (versão/CPU) no carregamento
- [x] 4.6 Métricas (instâncias residentes, hits/misses, latência) em formato Prometheus num socket próprio (integração com o painel existente fica para a seção 6)
- [x] 4.7 Testes: página residente, carga fria, eviction, instância runaway, artefato incompatível, header forjado

## 5. Borda (Caddy)

- [x] 5.1 Configurar certificado wildcard (DNS-01) para o domínio base pSEO (`ops/pseo/site.caddy`, opt-in; emissão real depende do domínio e do token DNS, ainda não testada)
- [x] 5.2 `reverse_proxy` para `unix//` com extração de tenant/slug e sobrescrita de headers do cliente
- [x] 5.3 Resposta 502 com daemon fora do ar sem afetar as demais rotas
- [x] 5.4 Teste de integração ponta a ponta (TLS → Caddy → daemon)

## 6. Benchmark e documentação

- [x] 6.1 Gerar 3.000+ páginas sintéticas e medir memória residente, p50/p99 no daemon e no Caddy em 1 vCPU/1 GB
- [x] 6.2 Comparar com arquivos estáticos em mmap e registrar a decisão sobre manter o Wasm (recomendação registrada em docs/pseo-benchmark.md; a decisão final é do dono do produto)
- [x] 6.3 Documentar operação (ingestão, lote, build, deploy, rollback) e atribuição GeoNames

## 7. Backend estático (decisão de 2026-11-13: substitui o Wasm das seções 3 e 4)

- [x] 7.1 Formato `pack1` com validação de limites (`pack.h`) e build que grava `<tenant>.pack` + `.meta.json` de forma atômica e reprodutível
- [x] 7.2 Daemon com pool LRU de packs mapeados, verificação de hash/formato/estrutura e rejeição de pack adulterado ou hostil
- [x] 7.3 Remover o caminho Wasm (host, módulo stub, toolchain) e ajustar testes, release, unit do systemd e scripts de benchmark
- [x] 7.4 Reexecutar o benchmark com o novo backend e atualizar `docs/pseo-benchmark.md`
- [x] 7.5 Provedor Claude (Messages API) como padrão, com teto de US$ 2 e preço por modelo
- [x] 7.6 Domínio `pseo.ideiasemacao.com.br` ao lado do curinga da plataforma, coberto no teste ponta a ponta
- [ ] 7.7 Executar um lote real com `ANTHROPIC_API_KEY` (começar com `--limit 3`) e revisar as páginas por amostragem
- [ ] 7.8 Emitir o certificado wildcard real por DNS-01 no GoDaddy e conferir o roteamento em produção

