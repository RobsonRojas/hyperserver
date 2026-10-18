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
| `LLM_MODEL_PRIMARY` | `claude-haiku-4.5` | Modelo primário |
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

## 4. Solução de problemas

| Sintoma | Causa provável | Ação |
|---|---|---|
| IA nunca responde (só o erro determinístico) | Sem `ANTHROPIC_API_KEY` ou `LLM_ENABLED=false` | Confira o ambiente do processo do edge |
| `orçamento mensal de LLM atingido` no log | `LLM_MONTHLY_BUDGET_USD` estourado | Zere `.llm_budget_state.json` ou suba o teto |
| `schema_reject: true` no log de uso | Modelo retornou ferramenta/argumentos fora do contrato | Ajuste o system prompt; rode `--mode live` para medir |
| Respostas lentas | Provider degradado | Reduza `LLM_TIMEOUT_SECONDS`; o fallback assume |
| Erros 401 do provider | Chave inválida/revogada | Renove a chave; o sistema degrada para determinístico |
