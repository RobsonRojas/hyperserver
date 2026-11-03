## Context

`llm_adapter._user_content` joins the instruction and `json.dumps(inventory)`; `build_inventory` already omits bulk content (it lists file names, item ids and titles, menu and text keys). The system prompt (268 tokens) and tool specs (653 tokens) are identical on every call. A golden set of 124 instructions and an `--mode live` evaluation exist in `tests/run_eval.py`; production runs the system Python (3.14).

### Medições feitas antes de implementar (Headroom 0.42.0, tiktoken `cl100k_base`)

- A biblioteca **não altera mensagens de usuário**, mesmo com JSON puro; só comprime resultados de ferramenta. Por isso o inventário é entregue a ela como um resultado de ferramenta descartável, e o texto comprimido volta para a mensagem de usuário original.
- Lista de itens (id e título), em tokens: 10 itens 272→232; 50 itens 1342→1142 (JSON compacto) →950 (biblioteca); 200 itens 5355→4555→3763; 500 itens 13380→11380→9388. O JSON compacto sozinho dá cerca de 15%, sem dependência; a biblioteca soma mais cerca de 17%, e o total é de 29 a 30% sobre o formato atual.
- A biblioteca troca a lista de objetos por uma tabela (`[50]{id:string,title:string}` e linhas `id,título`), válida e determinística, preservando 100% dos ids e títulos simples. Títulos com aspas, tabulação ou quebra de linha **são alterados**.
- Na lista de **arquivos** ela corta entradas (18 de 45 mantidas) e põe `<<ccr:… N_items_offloaded>>`; o modelo não tem a ferramenta de recuperação, então essa lista nunca deve passar por ela.
- Python 3.14.7: instala e comprime. A primeira chamada de cada processo custa cerca de 0,2 a 0,3 s (aquecimento); as seguintes, milissegundos. O import custa cerca de 0,05 s. Como cada customização roda em um processo novo, o aquecimento vale em toda chamada.
- Ordem de grandeza do ganho: a 50 itens, cerca de 390 tokens por pedido a mais que o JSON compacto; a 200 itens, cerca de 790.

## Goals / Non-Goals

**Goals:**
- Fewer tokens for large catalogs.
- Zero change in behaviour when off, and zero loss of exactness when on.
- No new network egress and no new always-on service.

**Non-Goals:**
- Compressing the system prompt or the tool schemas (static, and the model needs them exactly).
- Changing what data the inventory contains (that is the privacy requirement of the customizer itself).
- Replacing the provider's prompt caching or the deterministic-first path.

## Decisions

### D1 — Library in process, not the Headroom proxy
`compress()` is called inside the engine so nothing new listens on a port, no second process needs supervision, and the data never leaves the process. *Alternative:* point the Anthropic base URL at `headroom proxy`; it needs no code, but it is another service to run and secure, it sees the whole request including the key, and it would also touch parts we want untouched.

### D2 — Three modes, and only the item list goes to the library
`off` keeps today's request byte for byte. `compact` serialises the inventory without spaces (about 15%, standard library only) and never fails. `headroom` does that and also passes the item list, wrapped as a throwaway tool result, through the library, only when the inventory exceeds `LLM_COMPRESSION_MIN_TOKENS` (default 800, estimated at four characters per token); below that it sends the inventory unchanged. Menu, text keys, file names and the instruction are never given to the library, so they cannot be altered.

### D3 — Verify, then fall back
The customizer is correct only with exact ids and titles (the model matches a request such as "the beach house" to an id through the title). After compression the guard decodes the table and requires every original item to appear as the exact line `id,title`, with a matching count, otherwise it sends the original inventory. Items whose title has quotes, tabs or line breaks therefore make the whole list fall back, which is conservative on purpose. A bounded wall-clock limit (`LLM_COMPRESSION_TIMEOUT_MS`, default 1500, because the first call of every process takes 0.2 to 0.3 s) protects latency.

### D4 — Isolated optional dependency
`requirements-headroom.txt` pins `headroom-ai==0.42.0`, base package only. The base package pulls `litellm`, `tiktoken` and `pydantic`, so it is installed on its own in the engine's environment only when the feature is wanted, imported lazily, and verified by the deployment check. `[ml]` and `[all]` bring PyTorch and are out of scope.

### D5 — Vendor signals off before import
The library enables an anonymous telemetry beacon and a daily update check by default. The module sets `HEADROOM_OFFLINE=1`, `HEADROOM_TELEMETRY=off`, `HEADROOM_BEACON=off`, `HEADROOM_UPDATE_CHECK=off` and `DO_NOT_TRACK=1` before importing, and a test fails if the import path can reach the network.

### D6 — Evaluation decides, not the vendor's numbers
The vendor reports 60-95% savings on JSON, measured on its own scenarios. On our payload the library adds about 17% over plain compact JSON and about 30% over today's format, and the table it emits is the same shape one could write in a few lines of standard-library code. So the live evaluation on the 124-instruction set is the gate, and the decision may be to keep `compact` and leave the library off.

## Risks / Trade-offs

- [Compression changes an identifier] → exactness guard plus fallback, and a test with an adversarial inventory.
- [Savings are small for typical sites] → the threshold keeps small prompts untouched, and the measurement task may conclude that the right answer for small catalogs is to leave it off (the proposal accepts that outcome).
- [Heavy transitive dependencies on the server] → optional, isolated, version pinned, checked by `verify`, removable by deleting one requirements file.
- [Python 3.14 support of the dependency tree] → install and import on the production Python is an explicit task before any enablement.
- [A vendor release changes behaviour] → pinned version, upgrade only through the evaluation gate.

## Migration Plan

Additive and off by default. Rollout: measure, install on the server in the isolated environment, run the live evaluation with and without, enable `LLM_COMPRESSION=headroom` only if the gate passes. Rollback: set `LLM_COMPRESSION=off` (immediate) and optionally remove the package.
