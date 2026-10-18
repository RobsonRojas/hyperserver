# Proposal: add-llm-customizer

## Why

O customizador (`site_agent.py`) é determinístico por regex e só entende 3 tipos de instrução simples; qualquer pedido fora disso retorna "instruction not understood" — a proposta de valor "customização por IA" do produto não existe na prática (risco B2 e item P1.1 de `ANALISE_RISCOS_OPORTUNIDADES_MERCADO.md`). Conforme `ESPECIFICACAO_LLM_CUSTOMIZADOR.md` (aprovada nesta sessão), integrar o **Claude Haiku 4.5** como interpretador de intenção transforma o agente em customizador de linguagem natural de verdade, mantendo todas as garantias atuais (validação por JSON Schema, whitelist de ferramentas, rollback, re-render seletivo).

## What Changes

- **Interpretador por LLM (tool calling)**: novo módulo `ai-landing-engine/llm_adapter.py` que recebe a instrução + inventário compacto do site e devolve uma chamada de ferramenta de lista fechada (§5.3 da especificação), executada pelas funções **existentes** do `site_agent` — o LLM nunca escreve HTML nem toca arquivos.
- **Fluxo determinístico-primeiro**: o interpretador regex atual roda primeiro ($0/50 ms); o LLM só é chamado quando o determinístico não entende (hoje = erro). `LLM_ENABLED=false` restaura 100% o comportamento atual.
- **Catálogo de 8 ferramentas**: `change_header_color`, `change_header_text`, `set_text`, `update_item`, `add_menu_entry`, `remove_menu_entry`, `replace_in_file` (match literal obrigatório), `noop` (ambiguidade → resposta amigável, nunca adivinhar).
- **Configuração por env**: `LLM_PROVIDER_PRIMARY=anthropic`, `LLM_MODEL_PRIMARY=claude-haiku-4.5`, fallback `gemini-3.1-flash` (F3), `LLM_TIMEOUT_SECONDS=10`, `LLM_MAX_RETRIES=1`, `LLM_MONTHLY_BUDGET_USD=20` (auto-disable → determinístico), `LLM_LOG_PROMPTS=false` (LGPD).
- **Privacidade**: inventário mínimo enviado ao provider (ids/títulos, não descrições inteiras), zero data retention, prompts nunca em log por default.
- **Observabilidade**: registro por customização (`llm_used`, tool, ok/err, latência, tokens, custo estimado, retries, schema_reject).
- **Validação**: golden set `tests/eval_set.jsonl` (≥120 instruções pt-BR/EN: 40% simples, 30% novas, 20% ambíguas→noop, 10% adversariais) + runner de eval no CI com gate (≥95% tool call correta, ≥98% schema válido, 0 regressão no determinístico).
- **BREAKING (nenhum)**: comportamento atual preservado — instruções já suportadas continuam no caminho determinístico; o LLM é aditivo.

## Capabilities

### New Capabilities

_(nenhuma — a capacidade vive dentro de `ai-site-customizer`)_

### Modified Capabilities

- `ai-site-customizer`: novos requisitos de interpretação por LLM com contrato de ferramentas fechado, fallback determinístico, orçamento/custo limitado, observabilidade de cada customização e ausência de vazamento de segredos/dados — sem alterar os requisitos existentes de edição, re-render e permissão.

## Impact

- **Novo código**: `ai-landing-engine/llm_adapter.py` (adaptador Anthropic/Google com contrato próprio de ferramentas), `ai-landing-engine/tests/test_llm_adapter.py`, `ai-landing-engine/tests/eval_set.jsonl` + runner de eval.
- **Modificado**: `ai-landing-engine/site_agent.py` (fluxo determinístico-primeiro + chamada do adaptador no fallback; novas mutações `add/remove_menu_entry`), `ai-landing-engine/requirements.txt` (cliente do provider).
- **Configuração**: `.env.example` com variáveis LLM_*; chaves fora do repo.
- **CI**: passo de eval no workflow existente (mudança `add-ops-foundation`, se já aplicada; senão criar junto com o pipeline).
- **Especificação**: delta em `ai-site-customizer`.
- **Dependência externa**: Anthropic API (chave `ANTHROPIC_API_KEY`); sem chave → modo determinístico (nunca falha por falta de LLM).
