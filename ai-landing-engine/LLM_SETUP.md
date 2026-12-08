# LLM no Customizador — Configurar, Integrar e Testar

Guia operacional da integração descrita em `ESPECIFICACAO_LLM_CUSTOMIZADOR.md` e implementada em `ai-landing-engine/llm_adapter.py` (change OpenSpec `add-llm-customizer`).

Resumo: o interpretador por regex continua sendo o caminho primário. Quando ele não entende a instrução, o **Claude Haiku 4.5** (Anthropic) resolve a intenção como uma chamada de ferramenta de uma lista fechada, e a execução passa pelo pipeline existente do `site_agent` (validação por JSON Schema, snapshot/rollback, re-render seletivo). O LLM nunca escreve HTML nem toca arquivos.

> **Ainda não tem chave?** O passo a passo completo para criar a conta, gerar a chave da Anthropic e configurá-la (`.env` ou systemd, com segurança) está em [`TUTORIAL_ANTHROPIC_API_KEY.md`](../TUTORIAL_ANTHROPIC_API_KEY.md).

```
instrução ──► regex (custo $0) ──entende──► aplica e responde
                 │ não entende
                 ▼
        llm_adapter (Haiku 4.5; fallback Gemini 3.1 Flash)
                 ▼
   tool call validado ──► funções existentes do site_agent ──► rollback se falhar
```

## 1. Configurar

### 1.1 Variáveis de ambiente

Copie `.env.example` → `.env` na raiz (o edge host carrega o `.env` e repassa o ambiente ao engine). Mínimo para ativar a IA:

```bash
ANTHROPIC_API_KEY=sk-ant-...        # obrigatória (primário)
LLM_ENABLED=true                     # default; false = desliga a IA
```

Todas as variáveis (com defaults):

| Variável | Default | Descrição |
|---|---|---|
| `LLM_ENABLED` | `true` | Kill switch. `false` = 100% determinístico |
| `ANTHROPIC_API_KEY` | — | Chave do provider primário. Sem ela, modo determinístico |
| `LLM_PROVIDER_PRIMARY` | `anthropic` | Provider primário |
| `LLM_MODEL_PRIMARY` | `claude-haiku-4-5` | Modelo primário |
| `GOOGLE_AI_API_KEY` | — | Chave do fallback (opcional) |
| `LLM_PROVIDER_FALLBACK` | `google` | Provider secundário |
| `LLM_MODEL_FALLBACK` | `gemini-3.1-flash` | Modelo secundário |
| `LLM_TIMEOUT_SECONDS` | `10` | Timeout por chamada |
| `LLM_MAX_RETRIES` | `1` | Retries por provider antes de escalar |
| `LLM_MONTHLY_BUDGET_USD` | `20` | Teto mensal; ao ser atingido, a IA desativa sozinha até o reset mensal |
| `LLM_LOG_PROMPTS` | `false` | Log de prompts (LGPD: manter `false` em produção) |
| `LLM_USAGE_LOG_PATH` | `ai-landing-engine/llm_usage.jsonl` | Log estruturado de uso |
| `LLM_BUDGET_STATE_PATH` | `ai-landing-engine/.llm_budget_state.json` | Estado do contador de orçamento |
| `LLM_PROMPTS_LOG_PATH` | `ai-landing-engine/llm_prompts.jsonl` | Log de prompts (só com `LLM_LOG_PROMPTS=true`) |

**Nunca commite chaves.** `.env` está no `.gitignore`; em produção use o ambiente do systemd ou secret manager.


#### Trocar o provedor (Anthropic ou Gemini) só pelo `.env`

Cada provedor tem a **sua própria chave** e o **seu modelo padrão**, em qualquer papel; o papel (primário ou fallback) só define a
ordem. Nomes aceitos: `anthropic` e `google` (`gemini` vale como `google`). Linha vazia vale como o padrão. Um provedor sem chave é
ignorado, e um nome desconhecido também (sem aparecer em mensagens).

| Quero | `.env` |
|---|---|
| Anthropic, com Gemini de reserva (padrão) | `ANTHROPIC_API_KEY=…` e, opcional, `GOOGLE_AI_API_KEY=…` |
| **Só Gemini** | `GOOGLE_AI_API_KEY=…`, `ANTHROPIC_API_KEY=` (vazia) e `LLM_PROVIDER_PRIMARY=gemini` |
| Gemini primeiro, Anthropic de reserva | as duas chaves, `LLM_PROVIDER_PRIMARY=gemini`, `LLM_PROVIDER_FALLBACK=anthropic` |

Um modelo de outro provedor (por exemplo `claude-…` com o provedor Gemini) é ignorado e vale o padrão do provedor. Depois de mudar,
reinicie o serviço e rode `sudo ops/check-llm.sh`: ele verifica o provedor escolhido (a chave do Gemini vai em cabeçalho, nunca na
URL). O agente em ciclo (2.4) funciona com os dois provedores.

**Custo:** o orçamento mensal usa o preço do modelo; um modelo do Gemini fora da tabela usa o preço padrão do Gemini
(US$ 0,30 por milhão de tokens de entrada e US$ 1,20 de saída), e não o da Anthropic.

**Limite conhecido:** o formato das chamadas ao Gemini foi validado contra um servidor simulado, não contra a API real. Se a
primeira chamada falhar com `config` (HTTP 400), confira o nome do modelo; com `auth`, a chave.

### 1.2 Pré-requisitos de privacidade (produção)

- Conta Anthropic (ou Google) em modo **zero data retention** / Enterprise API.
- DPA assinado com o provider antes de tratar dados de tenants (LGPD).
- Confirme preços atuais nas páginas oficiais antes de plugar (os defaults de custo do adaptador estão em `llm_adapter._PRICES`).

## 2. Integrar

### 2.1 Fluxo já integrado (nada a fazer)

- `site_agent.apply_instruction()` (usado pelo CLI `site_agent.py apply` e pelo endpoint `/api/agent` do edge) **já tenta o determinístico primeiro** e só chama o LLM quando o regex falha.
- Sem chave / `LLM_ENABLED=false` / orçamento estourado / provider fora: a resposta é exatamente a do sistema antigo (`{"error": "instruction not understood: ..."}`), com rollback garantido.

### 2.2 Catálogo de ferramentas (lista fechada)

O modelo só pode emitir estas chamadas (`llm_adapter.TOOL_SPECS`):

| Ferramenta | Argumentos |
|---|---|
| `change_header_color` | `color` (hex) |
| `change_header_text` | `text` |
| `set_text` | `key` (chave do bloco `texts`), `value` |
| `update_item` | `item_id` (precisa existir), `fields` |
| `add_menu_entry` | `label`, `href` (`/...` ou `http(s)://`) |
| `remove_menu_entry` | `href` (match exato) |
| `replace_in_file` | `relpath`, `old` (precisa existir literalmente), `new` |
| `noop` | `reason` (instrução ambígua/fora de escopo → resposta amigável) |

Para adicionar uma ferramenta nova: adicione a entrada em `TOOL_SPECS`, crie a mutação determinística correspondente em `site_agent.py` e exponha em `_execute_tool()`. Nada mais — validação, log e rollback são herdados.

### 2.3 Integração programática (Python)

```python
import sys; sys.path.insert(0, "ai-landing-engine")
import llm_adapter, site_agent

# Via pipeline completo (recomendado — determinístico primeiro):
site_agent.apply_instruction("output/meusites.com", "adicione uma entrada Blog no menu")

# Só a interpretação (sem aplicar):
inv = llm_adapter.build_inventory("output/meusites.com")
result = llm_adapter.interpret("adicione uma entrada Blog no menu", inv)
# result == {"tool": "add_menu_entry", "args": {...}, "provider": ..., "cost_usd": ...}
```

### 2.4 O agente em ciclo (leitura, pergunta, prévia e desfazer)

Para qualquer tipo de site, quando o interpretador simples não entende o pedido e há um provedor com chave (Anthropic ou Gemini), o agente trabalha em um
ciclo curto em vez de uma chamada só (openspec: `ai-agent-loop`):

1. **Ler**: `search_in_files` (texto ou regex simples, inclusive dentro de scripts) e `read_range` (até 4000 caracteres). Só leem.
2. **Perguntar**: `ask_user`, com 2 a 4 opções. O painel mostra botões; a sessão expira em 15 minutos.
3. **Editar** uma ou mais vezes, **em uma cópia do site**: nada é publicado.
4. **Prévia**: o painel mostra o antes e o depois de cada trecho. **Aplicar alteração** reaplica as edições no site real (e só então
   conta na cota); **Descartar** apaga a sessão. Depois de aplicar, **Desfazer** restaura a última alteração (um nível, até 20 MB).

Limites por pedido: `LLM_AGENT_MAX_STEPS` (6), `LLM_AGENT_MAX_USD` (0,15), `LLM_AGENT_MAX_SECONDS` (80). Cada passo entra no
`llm_usage.jsonl` com `path: "agent-loop"` e no orçamento mensal. Custo típico: US$ 0,02 a 0,10 por pedido que chega à prévia
(antes, ~US$ 0,006). `LLM_AGENT_STRONG_MODEL` faz uma segunda tentativa com um modelo mais forte quando o simples desiste.
`LLM_AGENT_LOOP=false` volta ao agente de uma chamada, que aplica direto. O ciclo usa o provedor primário configurado (Anthropic ou Gemini).

## 3. Testar

### 3.1 Testes unitários (offline, sem chave, sem custo)

```bash
cd ai-landing-engine
python3 -m unittest discover -s tests -v
```

45 testes cobrem: contrato de ferramentas, tradução de formato dos dois providers, inventário mínimo (sem descrições), budget guard, logs de uso/prompts, fallback, rejeição de tool call inválido, path traversal e o fluxo determinístico-primeiro.

### 3.2 Golden set (124 instruções pt-BR/EN)

```bash
cd ai-landing-engine
python3 tests/run_eval.py                        # modos offline (CI)
python3 tests/run_eval.py --mode live            # com ANTHROPIC_API_KEY definida
```

- `deterministic` — as 50 instruções suportadas pelo regex devem funcionar com a IA desligada (gate: zero regressão).
- `contract` — as 74 expectativas de ferramenta devem ser válidas no catálogo e executáveis num site fixture (gate offline; roda no CI).
- `live` — mede o modelo real: **≥95%** de tool call correta, **≥98%** de schema válido na 1ª tentativa. Gasta ~US$ 1 por execução; rode antes de mudar prompts/modelo e ao atualizar de versão do modelo.

O CI (`.github/workflows/ci.yml`) roda os testes unitários + eval offline em cada push, sem segredo.

### 3.3 Teste manual E2E

```bash
cd ai-landing-engine
python3 site_render.py instantiate --template real-estate --domain teste.local --output output
python3 site_agent.py apply --site-dir output/teste.local \
    --instruction "adicione uma entrada Blog no menu com link /blog"
cat output/teste.local/index.html | grep -o 'Blog'   # deve aparecer no menu
LLM_ENABLED=false python3 site_agent.py apply --site-dir output/teste.local \
    --instruction "qualquer coisa estranha"          # deve responder o erro determinístico antigo
```

Ambiguidade deve responder `{"error": "não entendi a instrução: ..."}` sem alterar nada.

### 3.4 Auditoria de custo e uso

```bash
tail -n 5 ai-landing-engine/llm_usage.jsonl | python3 -m json.tool --json-lines
```

Cada linha traz: `path` (primary/fallback), `tool`, `ok`, `latency_ms`, `tokens_in/out`, `cost_estimate_usd`, `retry_count`, `schema_reject` e `site_hash` (nunca o conteúdo do site). As instruções que mais caem em `noop` indicam as próximas ferramentas a implementar.

## 3.5 Compressão do prompt (opcional, desligada por padrão)

Cada instrução envia ao provedor o prompt de sistema, o catálogo de ferramentas e o inventário do site. Só o inventário
cresce com o catálogo do cliente, então só ele é tocado; a instrução, o prompt de sistema e as ferramentas nunca mudam.

`LLM_COMPRESSION` escolhe o modo:

| Modo | O que faz | Dependência |
| --- | --- | --- |
| `off` (padrão) | A requisição é exatamente a de antes. | nenhuma |
| `compact` | Serializa o inventário sem espaços. Nunca falha. | nenhuma |
| `headroom` | `compact` mais a biblioteca [Headroom](https://github.com/headroomlabs-ai/headroom) na lista de itens, só quando o inventário passa de `LLM_COMPRESSION_MIN_TOKENS` (800, estimado a 4 caracteres por token). | `requirements-headroom.txt` |

`LLM_COMPRESSION_TIMEOUT_MS` (1500) limita o tempo da biblioteca: a primeira chamada de cada processo leva de 0,2 a 0,3 s
(aquecimento) e, como cada customização roda em um processo novo, isso vale em toda chamada. Estourou o limite, a
requisição segue com o inventário original.

### O que foi medido (Headroom 0.42.0, `tiktoken` cl100k_base, catálogo imobiliário de exemplo)

Tokens só da lista de itens (id e título):

| Itens | Formato de hoje | JSON compacto | Com Headroom |
| ---: | ---: | ---: | ---: |
| 10 | 272 | 232 | 232 |
| 50 | 1342 | 1142 | 950 |
| 200 | 5355 | 4555 | 3763 |
| 500 | 13380 | 11380 | 9388 |

Na requisição inteira (`python3 tests/measure_prompt_tokens.py`): cerca de **15%** a menos na mensagem do usuário só com
`compact` e cerca de **24%** com `headroom` a partir de 50 itens; com 3 itens a biblioteca não faz nada. Em dinheiro é
pouco: a 50 itens são cerca de 390 tokens por pedido além do `compact`, a 200 itens cerca de 790. O número que vale é o
`tokens_in` que o provedor reporta no log de uso, não esta estimativa (o estimador de 4 caracteres por token mostra 5%
onde o tokenizador real mostra 15%).

Achados que moldaram o desenho:

- A biblioteca **não altera mensagens de usuário**, nem com JSON puro; só comprime resultados de ferramenta. Por isso o
  inventário é entregue a ela como um resultado de ferramenta descartável e o texto comprimido volta para a mensagem original.
- Ela troca a lista de objetos por uma tabela (`[50]{id:string,title:string}` e linhas `id,título`), preservando ids e
  títulos simples, mas **altera títulos com aspas, vírgula, tabulação ou quebra de linha**.
- Na lista de **arquivos** ela corta entradas (18 de 45 mantidas) e deixa um marcador `<<ccr:…>>` de recuperação que o
  modelo não sabe usar. Por isso a lista de arquivos, o menu, as chaves de texto e a instrução nunca passam por ela.
- Cada item precisa voltar como a linha exata `id,título`; se um só mudar, a requisição original é enviada e o motivo
  vai para o log (`fallback_reason`). Catálogos com títulos "difíceis" simplesmente não são comprimidos.

### Decisão e como ligar

- **`compact` é seguro para ligar já**: sem dependência, sem risco, cerca de 15%.
- **`headroom` só deve ser ligado depois da avaliação com chave real**, que não foi feita (não havia chave de API na
  máquina de desenvolvimento). Em um ambiente com `ANTHROPIC_API_KEY`:

  ```bash
  python3 -m pip install -r requirements-headroom.txt     # ocupa cerca de 305 MB (puxa litellm, tiktoken, pydantic)
  python3 tests/run_eval.py --compare-compression         # 124 instruções, catálogo de 60 itens, com e sem
  ```

  A regra de aceitação está no relatório: **sem queda** de acerto de ferramenta nem de validade do esquema, compressão
  aplicada em pelo menos 90% das chamadas e pelo menos 10% menos tokens de entrada. Qualquer outro resultado imprime
  `KEEP OFF`. A economia pequena sobre o `compact` pode muito bem levar a essa decisão.
- Medir o seu próprio uso: `python3 tests/measure_prompt_tokens.py --usage-log /var/log/superserver/llm_usage.jsonl`
  mostra chamadas e `tokens_in` por dia.
- **Reverter**: `LLM_COMPRESSION=off` (imediato, sem deploy) e, se quiser, desinstalar o pacote.

### Privacidade

Nada novo sai do servidor: a compressão roda dentro do processo do motor, sem rede, e o provedor recebe o mesmo dado,
menor. Antes de importar a biblioteca o motor força `HEADROOM_OFFLINE=1`, `HEADROOM_TELEMETRY=off`, `HEADROOM_BEACON=off`,
`HEADROOM_UPDATE_CHECK=off` e `DO_NOT_TRACK=1`, porque ela envia por padrão um sinal anônimo de uso e consulta o PyPI
uma vez por dia. Não há novo subprocessador. O log de uso guarda apenas `compression` (`off`, `compact`, `applied`,
`skipped_small`, `fallback` ou `unavailable`), `tokens_saved_estimate` e `fallback_reason`, nunca conteúdo do site.
`./ops/setup-and-deploy.sh verify` tem a seção "llm compression" (pacote instalado, versão igual à fixada, compressão de
teste exata) e só avisa: sem o pacote o customizador funciona do mesmo jeito.

## 4. Solução de problemas

| Sintoma | Causa provável | Ação |
|---|---|---|
| IA nunca responde (só o erro determinístico) | Sem `ANTHROPIC_API_KEY` ou `LLM_ENABLED=false` | Confira o ambiente do processo do edge |
| `orçamento mensal de LLM atingido` no log | `LLM_MONTHLY_BUDGET_USD` estourado | Zere `.llm_budget_state.json` ou suba o teto |
| `schema_reject: true` no log de uso | Modelo retornou ferramenta/argumentos fora do contrato | Ajuste o system prompt; rode `--mode live` para medir |
| Respostas lentas | Provider degradado | Reduza `LLM_TIMEOUT_SECONDS`; o fallback assume |
| Erros 401 do provider | Chave inválida/revogada | Renove a chave; o sistema degrada para determinístico |
