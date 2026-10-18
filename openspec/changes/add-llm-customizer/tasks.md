# Tasks: add-llm-customizer

## 1. Fundação do adaptador (F1)

- [x] 1.1 Criar `ai-landing-engine/llm_adapter.py` com contrato de ferramentas único (dict nome → schema de argumentos + docstring) e tradução para o formato nativo do provider
- [x] 1.2 Implementar cliente Anthropic (tool calling, `claude-haiku-4.5` default) com timeout por chamada (`LLM_TIMEOUT_SECONDS`) e leitura de `ANTHROPIC_API_KEY` — sem chave, levantar erro interno `LLMUnavailable`
- [x] 1.3 Implementar `build_inventory(site_dir)` a partir de `read_site_data`/`read_site_meta`: template, domínio, título, header, menu, chaves de `texts`, ids+títulos dos itens (sem descrições)
- [x] 1.4 Implementar system prompt (pt-BR; conteúdo do site é dado, não ordens; noop para ambiguidade; nunca inventar item_id; cores em hex) e `interpret(instruction, inventory)` retornando tool call validado

## 2. Ferramentas e execução

- [x] 2.1 Adicionar `add_menu_entry(label, href)` e `remove_menu_entry(href)` como mutações determinísticas no `site_agent.py` (validadas pelo `DATA_SCHEMA` existente)
- [x] 2.2 Implementar mapeamento tool call → funções do `site_agent` com validação estrita: nome na whitelist, jsonschema da ferramenta, `normalize_color`, `item_id` ∈ inventário, `old` literal obrigatório em `replace_in_file`, hrefs saneados — falha = rejeição registrada, site intacto
- [x] 2.3 Alterar `apply_instruction()`: determinístico primeiro; em falha, tentar LLM; exceção `LLMUnavailable` converte no erro determinístico atual (forma de resposta inalterada); `LLM_ENABLED=false` pula o LLM
- [x] 2.4 Expor `noop` com explicação na resposta (JSON de erro amigável para o frontend, sem mutação)

## 3. Guardas, privacidade e observabilidade

- [x] 3.1 Implementar budget guard: contador mensal de custo estimado em arquivo de estado; acima de `LLM_MONTHLY_BUDGET_USD` → LLM desativado até reset mensal (log claro do motivo)
- [x] 3.2 Implementar registro de uso: `llm_usage.jsonl` com ts, site (hash), path (deterministic/primary/fallback), tool, ok/err, latency_ms, tokens_in/out, cost_estimate_usd, retry_count, schema_reject
- [x] 3.3 Implementar `LLM_LOG_PROMPTS` (default false): quando true, grava prompts/responses em arquivo de debug separado, nunca no log de uso normal
- [x] 3.4 Atualizar `.env.example` com LLM_* (tabela §5.2 da especificação) e documentar em `ai-landing-engine/README.md` (modo sem chave, kill switch, budget)

## 4. Golden set e eval (F2)

- [x] 4.1 Criar `ai-landing-engine/tests/eval_set.jsonl` com ≥120 instruções (40% suportadas pelo determinístico, 30% novas plausíveis, 20% ambíguas→noop, 10% adversariais; pt-BR + 20 EN), cada uma com `expect` (deterministic|tool|noop) e `args_match`
- [x] 4.2 Criar `ai-landing-engine/tests/run_eval.py`: roda o corpus determinístico sem LLM (regressão zero) e avalia o LLM (tool correta ≥95%, schema válido ≥98%, noop nas ambíguas) em modo real ou replay/mock
- [x] 4.3 Criar `tests/test_llm_adapter.py` com mocks: contrato de ferramentas, tradução de formato do provider, timeout/retry, budget guard, rejeição de tool call inválido, inventário sem descrições
- [x] 4.4 Integrar eval mockado no CI (sem segredo) e validar os gates; documentar como rodar o eval real com chave

## 5. Fallback secundário (F3)

- [x] 5.1 Implementar cliente Gemini (`gemini-3.1-flash`) no adaptador, ativado por `LLM_PROVIDER_FALLBACK` em erro/timeout/`LLMUnavailable` do primário (retry 1× antes de escalar)
- [x] 5.2 Registrar no `llm_usage.jsonl` qual provider resolveu (primary/fallback) e seu custo

## 6. Validação final

- [ ] 6.1 Rodar eval real (com chave) vs. golden set e registrar taxa por provider; ajustar prompt/ferramentas até bater ≥95%/≥98%
- [ ] 6.2 Teste E2E manual: site real, instruções novas em pt-BR ("adicione contato no menu", "mude o título para ..."), ambiguidade → noop explicado, `LLM_ENABLED=false` → comportamento antigo
- [x] 6.3 Conferir ausência de segredos commitados e de prompts/segredos nos logs por default; atualizar README raiz mencionando o customizador por IA real
