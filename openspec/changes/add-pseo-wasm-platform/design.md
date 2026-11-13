## Context

Ver proposal.md (Why). O edge-host (C++) já serve os sites atuais e o terminador TLS (spec `tls-termination`) fica à frente. O módulo pSEO é um segundo caminho de serving, independente, para páginas hiper-locais pré-geradas. Restrições: VPS de 1 vCPU / 1 GB; sem APIs de mapas externas; conteúdo gerado por LLM com custo controlado.

## Goals / Non-Goals

**Goals:**
- Pipeline reprodutível: geo DB → LLM → JSON validado → `.cwasm` → serving.
- Isolamento por tenant e pegada de memória limitada por orçamento.
- Medir (e não presumir) densidade e latência.

**Non-Goals:**
- Substituir o edge-host ou o motor Python.
- Editor visual ou painel de edição das páginas pSEO (fora desta mudança).
- Servir conteúdo dinâmico por requisição (formulários/CRM ficam nos sistemas existentes; a página apenas aponta para eles).

## Decisions

> **Atualização de 2026-11-13:** as decisões 1, 2, 3 e 5 abaixo descrevem a versão com WebAssembly. Foram substituídas pela seção 7 (backend estático), depois do benchmark. Mantidas aqui como registro; as seções "Achados da implementação" 3 e 4 e o resultado do benchmark documentam o que foi medido com o Wasm.

1. **Um módulo Wasm por tenant (nicho+cidade), com bairros como slugs dentro dele.** Alternativa: um módulo por página (milhares de instâncias, mais memória e overhead) ou um módulo único (sem isolamento). Escolha equilibra isolamento e contagem de instâncias.
2. **Wasmtime C API, AOT `.cwasm` via `wasmtime compile`.** Alternativa: WAMR/WasmEdge. Wasmtime tem AOT maduro, `mmap` de artefatos e limites por época/combustível. Artefatos só são válidos para a mesma versão do Wasmtime e conjunto de CPU; versão e features são gravadas no cabeçalho de metadados e verificadas no carregamento.
3. **Assets embutidos via `constexpr`/`#embed`/`xxd -i` em C++ compilado com wasi-sdk (wasm32, sem WASI).** O módulo exporta `handle(slug_ptr, slug_len) -> (ptr,len)` apontando para dados estáticos; o host copia ou escreve direto do ponteiro de memória linear no socket (zero-copy lógico). Resposta já comprimida (brotli/gzip pré-computada) junto ao HTML.
4. **Socket Unix com HTTP/1.1 mínimo entre Caddy e daemon**, loop de eventos epoll de uma thread (1 vCPU). Alternativa: FastCGI. HTTP é o que o `reverse_proxy` do Caddy fala sem módulos extras.
5. **LRU por orçamento de bytes**, não por contagem: o custo de uma instância é sua memória linear + metadados. Instâncias ociosas são descartadas; o `.cwasm` permanece em `mmap` (páginas do kernel reclamáveis).
6. **SQLite só no build/CLI**, nunca no caminho de serving. Páginas já contêm tudo.
7. **LLM por interface de provedor** (Anthropic Claude por padrão, OpenAI, Google AI Studio), com cache em disco por `(nicho, localidade, versão do prompt)`, para idempotência e retomada. Segue o preflight de soluções existentes: SQLite, Wasmtime e Caddy são reutilizados; apenas a CLI e o daemon são custom.

**Achados da implementação (seção 3):**
- O CLI `wasmtime compile` e o motor da C API têm padrões diferentes (coletor de lixo, `function_references`). Um `.cwasm` compilado com os padrões do CLI é recusado pelo host. As flags de compilação (`kCompileFlags` em `build.h`) e a configuração do motor (`wasm_host.h`) precisam espelhar-se: GC desligado, combustível ligado, `--target x86_64-unknown-linux-gnu` (código base portável, sem recursos da CPU de build).
- Custo medido (cidade com 12 bairros, 13 páginas): `.cwasm` de 130 KB; memória linear de 192 KB por instância; HTML de 7 KB por página, 1,4 KB em gzip. Há ~19 KB de custo fixo por módulo. Em 3.000 tenants residentes isso dá ~580 MB só de memória linear, fora o custo de store/instância do Wasmtime: a meta de 3.000 a 5.000 só fecha com o LRU descartando ociosos; o benchmark (6.1) deve confirmar.
- Páginas de bairro saem com `noindex` por padrão: o conteúdo da IA é por cidade, então páginas de bairro com o mesmo texto seriam doorway pages. Só indexam com `--index-neighborhoods 1`, depois de haver conteúdo próprio por bairro.
- `wasmtime_module_deserialize_file` confia no arquivo como código nativo: o daemon deve checar o hash do `.meta.json` antes de carregar.

**Achados da implementação (seção 4):**
- `pseo-hostd` é single-thread com epoll (1 vCPU): o pool não precisa de locks e o ponteiro para a página na memória linear vale até a resposta ser copiada para o buffer da conexão (uma cópia por requisição, aceita).
- Verificação preguiçosa: a varredura lê só os `.meta.json`; o sha256 do `.cwasm` é conferido na primeira carga. Reinício com milhares de artefatos é instantâneo. Artefato adulterado ou de outra versão do Wasmtime é recusado (502) e lembrado, sem reler o arquivo. Falha por combustível ao instanciar é erro da requisição (500), não veredito sobre o artefato.
- Custo no pool = tamanho do `.cwasm` + memória linear, contado por orçamento de bytes. O mapeamento do `.cwasm` é do Wasmtime e pode ser recuperado pelo kernel, então o RSS real tende a ficar abaixo do contado; o benchmark (6.1) mede.
- Roteamento só por `X-Pseo-Tenant`/`X-Pseo-Slug`: cabeçalho ausente, vazio, duplicado ou fora de `[a-z0-9-]` dá 400; a URL nunca escolhe o tenant. O socket de páginas é 0660 e há `--allow-uid` (SO_PEERCRED); métricas ficam em outro socket 0600.
- Runaway coberto por teste com um módulo que nunca retorna (`tests/wasm/module_runaway.cpp`): combustível aborta, 500, instância descartada, demais tenants intactos.
- Reload: SIGHUP reescaneia; artefato com hash novo é recarregado na próxima requisição.

**Achados da implementação (seção 5):**
- O Caddy do projeto já existia (`ops/Caddyfile.compose`, wildcard DNS-01 da plataforma). O pSEO entra como arquivo opt-in em `ops/pseo/enabled/` (importado por glob; diretório vazio = nada muda) e as rotas ficam em `ops/pseo/routes.caddy`, o mesmo arquivo usado pelo teste.
- Tenant = primeiro label do host; slug = um segmento de caminho. Caddy valida `[a-z0-9-]` e responde 404 sozinho para o resto, então o daemon só vê entrada já saneada. Caddy não envia header de valor vazio, então a página da cidade usa o slug `/` (nunca é slug válido); o daemon aceita `/` e vazio.
- `map` com regex do Caddy 2.8 não expande grupos de captura nas saídas; as rotas usam `header_regexp`/`path_regexp` nomeados (`{http.regexp.<nome>.N}`).
- `header_up` substitui o header do cliente; testado com tenant e slug forjados. Sem `encode` no Caddy: o gzip é o do próprio módulo e passa sem alteração.
- Caminho `/batel%2f..` é normalizado pelo Caddy para `/` e serve a página da cidade do próprio tenant (sem escalada). Socket em volume compartilhado (`PSEO_RUN_DIR`); caminhos de socket Unix têm limite de 107 bytes.
- Teste ponta a ponta (`pseo/tests/e2e_edge.sh`) usa Caddy stock 2.8.4 com CA local (`tls internal`): não cobre DNS-01 nem Let's Encrypt, que exigem domínio e token reais.

**Resultado do benchmark (seção 6, detalhes em `docs/pseo-benchmark.md`):**
- 3.000 tenants residentes: 799 MB de RSS (94% mapeado de arquivo, recuperável), dentro de 1 GB num cgroup de 1 GB, mas sem folga; 5.000 só cabem com o LRU evictando. Acerto warm: ~2,5 µs no daemon, ~10 µs no cliente; carga fria de instância ~0,6 ms domina o p99.
- Mesmas páginas como arquivos estáticos: mesma latência warm, sem cauda fria (p99,9 de 13 µs contra 874 µs) e 8 MB contra 800 MB de memória. O Wasm só se justifica se houver lógica dinâmica por tenant ou código não confiável; hoje o módulo é sempre o mesmo stub e o único dado por tenant é HTML gerado por nós. **Recomendação: servir páginas estáticas por um backend de arquivos, mantendo roteamento, Caddy e release; manter Wasm só se houver lógica dinâmica por tenant no roadmap.** Decisão pendente do dono do produto.
- Medido nesta máquina de 16 núcleos com 2 fixados, cache de página quente, conteúdo sintético e tráfego zipf assumido; não substitui medição na VPS real.

## Seção 7: backend estático (decisão de 2026-11-13, substitui o Wasm)

Decidido pelo dono do produto depois do benchmark (`docs/pseo-benchmark.md`): servir páginas estáticas. O que mudou:

- **Artefato:** um arquivo `<tenant>.pack` (formato `pack1` em `src/pack.h`: magic, índice ordenado por slug com offsets, HTML e gzip de cada página) mais `<tenant>.meta.json` com sha256 e tamanho. Sem compilador, sem Wasmtime, sem wasi-sdk.
- **Daemon:** o mesmo `pseo-hostd`, mesmo contrato de roteamento e mesma configuração do Caddy. O pool LRU passa a conter packs mapeados com `mmap` (custo = tamanho do arquivo); uma página servida é uma busca binária no índice mapeado e uma cópia para o buffer da conexão.
- **Segurança:** o pack é dado, não código. Mesmo assim o daemon confere formato, tamanho e sha256 contra o `.meta.json` e valida todos os offsets antes de servir; arquivo que muda depois da verificação é pego na validação do mapeamento. Packs nunca são reescritos no lugar (truncar um arquivo mapeado derruba o processo com SIGBUS): o build grava em nome temporário e renomeia, e releases são diretórios novos.
- **Removido:** `wasm_host.h`, o módulo stub, o teste de build Wasm, `fetch_toolchain.sh`, limites de memória e combustível por instância e a métrica de traps. O código fica no histórico do git (commits das seções 3 e 4).
- **Medido com o novo backend** (3.000 tenants, mesma máquina e método): ver `docs/pseo-benchmark.md`.
- **LLM:** Claude (Messages API por HTTP via curl, pois não há SDK C++ oficial), modelo padrão `claude-opus-5-5`, teto padrão de US$ 2 por lote, `--effort` opcional. Sem chave configurada neste ambiente: o provedor foi testado só contra respostas simuladas.
- **Domínio:** o wildcard do pSEO fica um nível abaixo do da plataforma (`*.pseo.ideiasemacao.com.br`, tenants como `encanador-curitiba.pseo.ideiasemacao.com.br`), porque `*.ideiasemacao.com.br` já pertence à plataforma e um curinga cobre exatamente um rótulo. Testado com os dois curingas no mesmo Caddy.

## Risks / Trade-offs

- **Ganho do Wasm é discutível**: HTML estático em mmap serviria igual; o Wasm entrega isolamento e um contrato de artefato único. → Task de benchmark compara com arquivos estáticos e é critério de decisão para seguir.
- **Metas de 3.000–5.000 páginas/1 GB e TTFB em µs não garantidas**: o TTFB no cliente é dominado por rede/TLS. → Medir no daemon e no terminador separadamente; falhar o check se estourar memória.
- **Conteúdo fino/duplicado de pSEO pode ser penalizado pelo Google** → validação de duplicidade e dados locais reais; amostragem manual antes de publicar.
- **LLM pode alucinar dados locais** (telefones, regulamentos) → prompt proíbe dados de contato/legais inventados; schema rejeita; revisão por amostragem.
- **Build/ABI**: compatibilidade `.cwasm` ↔ Wasmtime → fixar versão, recompilar tudo ao atualizar.
- **Certificado wildcard** exige DNS-01 e credenciais do provedor DNS → documentar; limites de taxa do Let's Encrypt.
- **Licenças**: GeoNames exige atribuição CC-BY; IBGE é dado público.

## Migration Plan

Aditivo: novo diretório `pseo/` e novo vhost no Caddy. Rollback = remover o vhost e parar o daemon; nada existente é alterado.

## Open Questions

- ~~Domínio base do pSEO e provedor DNS~~ Definido: `pseo.ideiasemacao.com.br`, DNS no GoDaddy (módulo já usado pela plataforma). Falta emitir o certificado de verdade.
- ~~Provedor de LLM e teto de custo~~ Definido: Claude, US$ 2 por lote. Falta uma execução real.
- ~~Manter o backend Wasm~~ Decidido: estático (seção 7).
- Fonte de bairros para o BR (IBGE não publica bairros para todos os municípios; alternativas: malha de bairros do Censo, OSM/GeoNames).
