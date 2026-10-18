# Design: add-llm-customizer

## Context

`site_agent.py` interpreta instruções por regex (3 casos: cor/texto do cabeçalho, campos de item) e, em caso de erro, falha. As funções de mutação (`change_header_color`, `update_item`, `replace_in_file`, ...), o `DATA_SCHEMA`, o snapshot/rollback e o re-render seletivo já existem e são o executor seguro. `ESPECIFICACAO_LLM_CUSTOMIZADOR.md` define o modelo (Claude Haiku 4.5 primário, Gemini 3.1 Flash secundário), o catálogo de ferramentas, a configuração e os critérios de aceite. Restrições do repositório: edge invoca o engine por CLI (`popen()`), engine é Python stdlib-friendly com `jsonschema` já presente.

## Goals / Non-Goals

**Goals:**
- Interpretação NL ampla via Haiku 4.5 com contrato fechado de ferramentas, executado pelo pipeline existente.
- Determinístico-primeiro: zero custo/latência para o suporte atual, kill switch por env.
- Guardas de orçamento, timeout, retry e privacidade (inventário mínimo, logs off).
- Golden set + runner de eval como gate de regressão.

**Non-Goals:**
- Gerar HTML/CSS pelo modelo ou agente multi-turno de conversação.
- Self-hosting de modelo (break-even documentado ~US$ 5–8k/mês).
- Preview/desfazer no dashboard (P1.7, change futura) — aqui apenas o rollback técnico existente.
- Trocar o interpretador determinístico — ele permanece o caminho primário.
- Streaming de respostas.

## Decisions

### D1 — Camada de intenção, executor existente
Fluxo: `apply_instruction()` tenta regex → falha → `llm_adapter.interpret(instruction, inventory)` → tool call validado → as funções **existentes** do `site_agent` executam. *Por quê:* toda mutação herda `validate_data` + snapshot/rollback + re-render sem novo código de escrita; o LLM não recebe privilégios. *Alternativa descartada:* modelo escrevendo arquivos (contraria a arquitetura e anula as garantias).

### D2 — `llm_adapter.py` com adaptador dual-provider e ferramentas próprias
Contrato de ferramentas definido uma vez em dict Python (nome, schema de argumentos, docstring) e traduzido para o formato nativo de cada provider (Anthropic tool use / Google function calling). Anthropic primário (Haiku 4.5), Gemini fallback (F3; em F1 o fallback é só o determinístico). HTTP via stdlib ou cliente mínimo do provider em `requirements.txt` — preferência pelo SDK oficial só se mantiver o footprint pequeno. Timeout por chamada (`LLM_TIMEOUT_SECONDS`) aplicado no cliente.

### D3 — Inventário compacto montado no adapter
`build_inventory(site_dir)` usa `read_site_data`/`read_site_meta`: template, domínio, título, header, menu, chaves de `texts`, e ids+títulos dos itens (sem descrições). ~1–2K tokens. *Por quê:* custo baixo, exposição mínima (LGPD), e o modelo só precisa de ids/títulos para rotear.

### D4 — Duas ferramentas novas como mutações determinísticas
`add_menu_entry(label, href)` e `remove_menu_entry(href)` viram funções novas no `site_agent` (mutações sobre `DATA_SCHEMA`, validadas pelo mesmo `validate_data`), expostas também ao interpretador regex/CLI futuramente. *Por quê:* o catálogo do LLM não pode prometer algo que o executor não faz.

### D5 — Validação estrita pós-modelo
Tool call recebido passa por: nome na whitelist → `jsonschema` do schema da ferramenta → sanitização (ex.: `normalize_color`, checagem de `item_id` ∈ inventário, `old` literal existente para `replace_in_file`, hrefs saneados). Falha = rejeição registrada (`schema_reject`), site intacto. Argumentos do LLM passam **exatamente** pelas mesmas validações de argumentos de usuário.

### D6 — Guardas de orçamento e disponibilidade
Contador mensal de custo estimado (tokens × preço configurado por modelo) em arquivo estado (ex.: `~/.llm_budget.json`); acima de `LLM_MONTHLY_BUDGET_USD` → `LLM_ENABLED` efetivo vira falso até reset mensal. Sem `ANTHROPIC_API_KEY` ou timeout/retry esgotados → exceção interna que `apply_instruction` converte no erro determinístico atual (forma de resposta inalterada).

### D7 — Observabilidade em log estruturado do engine
Cada tentativa LLM emite um registro JSON (arquivo configurável, default `ai-landing-engine/llm_usage.jsonl`): ts, site_dir hash (não o path cru se contain dado pessoal), path usado, tool, ok/err, latency_ms, tokens_in/out, cost_estimate_usd, retry_count, schema_reject. `LLM_LOG_PROMPTS=false` por default; se true, grava prompts/responses em arquivo separado com expurgo documentado.

### D8 — Golden set como contrato executável
`tests/eval_set.jsonl`: `{instruction, expect: "deterministic"|"tool name"|"noop", args_match?, lang}`. Runner `tests/run_eval.py`: roda 100% do corpus determinístico (deve passar sem LLM) e, com chave presente (ou `RECORD_MODE`/mock), avalia o LLM contra os alvos (tool correta ≥95%, schema válido ≥98%, noop nas ambíguas). No CI sem chave, o eval roda com o adapter em **modo replay/mock** — valida contrato e caminho determinístico; a avaliação real roda com chave em job noturno/label manual. *Por quê:* CI público não deve depender de segredo nem gastar tokens a cada push.

## Risks / Trade-offs

- [Tool call válido mas semanticamente errado (mutação errada)] → inventário só com ids reais; `noop` obrigatório para ambiguidade; gate ≥95% no golden set; rollback existente limita o dano.
- [Prompt injection via textos do site (item com instrução embutida)] → system prompt marca conteúdo do site como dado não-directivo; whitelist de ferramentas; argumentos validados (D5).
- [Custo/latência em picos] → budget guard (D6); timeout 10 s; determinístico-primeiro remove a maior parte do tráfego do LLM.
- [Mudança de API do provider] → contrato de ferramentas próprio (D2); providers isolados no adapter; eval protege regressões comportamentais.
- [Dependência de chave em CI] → modo replay/mock no CI (D8); eval real não-gating em push.
- [`popen()` do edge pode segurar worker durante a chamada LLM] → timeout rígido; risco conhecido T7, migração assíncrona é change futura.

## Migration Plan

1. F1: adapter + 8 ferramentas + fluxo determinístico-primeiro atrás de `LLM_ENABLED` (default on, mas sem chave = off efetivo) — deploy neutro.
2. F2: golden set + runner + gate no CI (mock) — protege o que vem depois.
3. F3: fallback Gemini + budget guard + métricas de custo.
4. Rollout: configurar `ANTHROPIC_API_KEY` em staging → rodar eval real → produção. **Rollback:** remover chave ou setar `LLM_ENABLED=false` — sistema volta ao comportamento de hoje, sem migração de dados.

## Open Questions

- SDK oficial Anthropic (dependência nova) vs. HTTP direto via stdlib — decidir na F1 medindo superfície de dependência; não afeta specs nem tasks (a tarefa é "cliente com timeout + tool calling").
- Job noturno de eval com chave real (custo ~US$ 1/execução) — depende do CI definido em `add-ops-foundation`; o runner fica pronto para agendar em qualquer scheduler.
