# Especificação — LLM para o Customizador de Sites (AI Site Customizer)

> **Documento:** especificação técnica e de seleção de LLM para o `site_agent.py`
> **Data:** 18/10/2026
> **Status:** proposta para aprovação
> **Referência de código:** `ai-landing-engine/site_agent.py`, `ai-landing-engine/main.py`, spec `openspec/specs/ai-site-customizer/spec.md`

---

## 1. Contexto e escopo

Hoje o customizador (`site_agent.py`) é **determinístico**: interpreta instruções em linguagem natural (pt-BR/EN) por regex e keywords e só entende 3 tipos de comando (cor do cabeçalho, texto do cabeçalho, campos de itens do catálogo). Instruções fora desse conjunto retornam `instruction not understood`. O pipeline de LLM especificado em `openspec/specs/ai-landing-engine/spec.md` usa mock (`main.py`).

Esta especificação define **qual LLM integrar e como**, para transformar o agente em um interpretador de verdadeira linguagem natural — sem perder as garantias atuais (validação por JSON Schema, rollback, re-render seletivo).

### 1.1 Perfil de carga de trabalho (extraído do código)

| Atributo | Valor |
|---|---|
| Tarefa | Instrução NL → **chamada de ferramenta estruturada** (tool call), não geração de HTML |
| Entrada | ~500–4.000 tokens (instrução + inventário do site: schema, config, ids dos itens) |
| Saída | ~50–300 tokens (JSON de mutação: `set_header_color`, `update_item`, ...) |
| Idioma | **pt-BR dominante**, com EN secundário |
| Latência | Interativa (usuário no dashboard espera resposta) — alvo **< 3 s** |
| Confiabilidade | Crítica: saída é validada contra `DATA_SCHEMA` (jsonschema) e aplicada com escrita em disco |
| Volume estimado (MVP) | 10²–10⁵ requisições/mês |
| Privacidade | Dados de sites de tenants (preços, endereços, textos) — contexto LGPD |

### 1.2 Princípio de arquitetura (não negociável)

O LLM fica **apenas na camada de intenção**. A cadeia é em 3 camadas:

```
Instrução NL ──► [1] LLM (tool call) ──► [2] Validação (JSON Schema + whitelists)
                                              │
                                              ▼
              [3] Execução determinística (funções existentes do site_agent)
                                              │
                          rollback em falha ◄─┴─► re-render seletivo
```

- O LLM **nunca** escreve HTML/CSS diretamente nem toca arquivos: ele emite apenas uma chamada de ferramenta da lista fechada da seção 4.3.
- O interpretador regex atual é **mantido como fallback** final (disponibilidade e determinismo para casos simples).
- Toda mutação passa por `validate_data()` + snapshot/rollback já existentes — o LLM não recebe nenhum privilégio novo.

---

## 2. Critérios de seleção

Pesquisa realizada em fontes de comparação de modelos (2026). Critérios ponderados para este workload específico:

| # | Critério | Peso | Justificativa |
|---|---|---|---|
| C1 | **Confiabilidade de saída estruturada** (JSON/tool calling) | 30% | Erro estrutural = requisição falha; mas pior que JSON inválido é *tool call errada* (mutação incorreta aplicada) |
| C2 | **Precisão de function calling** (roteamento certo de ferramenta + argumentos) | 25% | O modelo deve escolher entre ~8 ferramentas com argumentos corretos em pt-BR |
| C3 | **Compreensão multilíngue (pt-BR)** | 20% | Núcleo do produto é instrução em português |
| C4 | **Custo por requisição** | 15% | Custo absoluto é baixo, mas entra no preço do plano |
| C5 | **Latência** (TTFT + tokens/s) | 10% | UX interativa |

Fatores transversais: suporte a *tool calling* nativo na API, política de privacidade/zero-retention, disponibilidade no Brasil, facilidade de troca de provider.

---

## 3. Candidatos pesquisados (dados de meados de 2026)

### 3.1 Modelos gerenciados (API)

| Modelo | Preço (in/out por 1M tokens) | JSON confiável | Function calling (BFCL v3) | Multilíngue | TTFT | Contexto |
|---|---|---|---|---|---|---|
| **Claude Haiku 4.5** (Anthropic) | $0,80 / $4,00 | **99,2%** | **91,4%** | 88,1% | 280 ms | 200K |
| **Gemini 3.1 Flash** (Google) | **$0,30 / $1,20** | 97,6% | 84,7% | **92,6%** | **220 ms** | 1M |
| **GPT-5.5 Mini** (OpenAI) | $0,40 / $1,60 | 98,4% | 89,2% | 86,4% | 340 ms | 128K |

*Fonte: comparação "cheap tier" de 2026 (contracollective.com/blog/claude-haiku-4-5-vs-gemini-3-1-flash-vs-gpt-5-5-mini-cheap-tier-2026). Verificar preços atuais no momento da implementação.*

Notas:
- **Haiku 4.5** vence nos dois eixos críticos (C1 e C2): é o mais confiável em saída estruturada e no roteamento de ferramentas; não suporta fine-tuning.
- **Gemini 3.1 Flash** é ~2,5× mais barato e o **melhor em multilíngue** (relevante para pt-BR), além de mais rápido; perde 7 p.p. em function calling — com fallback determinístico e retry, essa lacuna é absorvível.
- **GPT-5.5 Mini** é competente em tudo e não vence em nada aqui; só faria sentido se já se estivesse no ecossistema OpenAI.

### 3.2 Open weights (self-hosted: Ollama/vLLM)

Modelos quantizados de 7B–14B (famílias Qwen 3.x, Gemma, Llama) rodam em hardware modesto com custo marginal ~zero e total privacidade. Porém, em 2026 o *break-even* de self-hosting vs. API fica na faixa de **US$ 5–8 mil/mês de gasto em inferência** — ordens de magnitude acima do volume do MVP. Adiciona complexidade operacional (GPU, serving, atualizações) que um time pequeno não tem.

**Conclusão:** inviável como primeira integração; manter como horizonte futuro (ver §9).

### 3.3 Estimativa de custo por requisição

Cenário: 3.000 tokens de entrada (instrução + inventário do site) + 200 de saída, 10.000 customizações/mês:

| Modelo | Custo/mês | Custo/requisição |
|---|---|---|
| Gemini 3.1 Flash | ≈ US$ 3,30 | ≈ US$ 0,00033 |
| GPT-5.5 Mini | ≈ US$ 4,40 | ≈ US$ 0,00044 |
| Claude Haiku 4.5 | ≈ US$ 9,80 | ≈ US$ 0,00098 |

Mesmo o mais caro custa **pouco menos de um centavo por 10 customizações** — em volumes de MVP a diferença de preço não justifica arriscar precisão. O custo só vira material (dezenas de dólares/mês) na casa de centenas de milhares de requisições, quando um *router* multi-modelo passa a valer a pena.

---

## 4. Decisão

### 4.1 Matriz ponderada

| Critério (peso) | Haiku 4.5 | Gemini 3.1 Flash | GPT-5.5 Mini |
|---|---|---|---|
| C1 Saída estruturada (30%) | **10** (99,2%) | 8 | 9 |
| C2 Function calling (25%) | **10** (91,4%) | 7 | 9 |
| C3 Multilíngue pt-BR (20%) | 8 | **10** | 7 |
| C4 Custo (15%) | 6 | **10** | 9 |
| C5 Latência (10%) | 9 | **10** | 7 |
| **Total ponderado** | **8,85** | **8,45** | 8,40 |

### 4.2 Recomendação

> **Modelo primário: `claude-haiku-4.5` (Anthropic)** — melhor confiabilidade estruturada e de roteamento de ferramentas; o erro aqui significa mutação errada no site do cliente, e a diferença de custo em volume de MVP é irrelevante (~US$ 10/mês vs. ~US$ 3/mês).
>
> **Modelo secundário/fallback de API: `gemini-3.1-flash` (Google)** — mais barato, mais rápido e melhor em pt-BR; entra como *failover* se a Anthropic estiver indisponível, e é o candidato natural para cargas futuras em lote (ex.: gerar textos SEO de mil itens).
>
> **Descartados:** GPT-5.5 Mini (não vence em nenhum critério relevante) e self-hosted (break-even ~US$ 5–8k/mês; complexidade acima da capacidade operacional atual).

**Cláusula de reavaliação:** a arquitetura de adaptador (§5) torna a troca de modelo uma mudança de variável de ambiente. Reavaliar a cada 6 meses ou quando um modelo novo mudar os eixos C1/C2 em >5 p.p. **Validar empiricamente antes de decidir** com o golden set de eval da seção 7 — os números de benchmark são globais, não medem "mude a cor do cabeçalho para verde musgo" em pt-BR.

---

## 5. Especificação da integração

### 5.1 Arquitetura do componente

Novo módulo `ai-landing-engine/llm_adapter.py`:

```
site_agent.apply_instruction()
        │
        ├── 1. Tenta interpretador determinístico (regex atual) ──► sucesso: aplica e retorna
        │         (mantém 100% das instruções já suportadas 100% offline)
        │
        └── 2. FALLBACK: llm_adapter.interpret(instruction, site_inventory)
                    │
                    ├── 2a. Tool call via provider primário (Haiku 4.5)
                    ├── 2b. Em erro/timeout/indisponibilidade: retry 1× → provider secundário (Gemini Flash)
                    ├── 2c. Schema validation do tool call (whitelist de ferramentas + argumentos)
                    └── 2d. Execução via funções existentes (change_header_color, update_item, ...)
                              └── falha de execução → CustomizationError (sem rollback parcial: snapshot já protege)
```

Decisão de design: **determinístico primeiro, LLM depois**. Instruções simples custam $0 e 50 ms; o LLM só é chamado quando o interpretador atual falha (que é o comportamento de erro hoje).

### 5.2 Configuração (env vars)

| Variável | Default | Descrição |
|---|---|---|
| `LLM_PROVIDER_PRIMARY` | `anthropic` | Provider primário |
| `LLM_MODEL_PRIMARY` | `claude-haiku-4.5` | Modelo primário |
| `LLM_PROVIDER_FALLBACK` | `google` | Provider secundário |
| `LLM_MODEL_FALLBACK` | `gemini-3.1-flash` | Modelo secundário |
| `ANTHROPIC_API_KEY` / `GOOGLE_AI_API_KEY` | — | Credenciais (nunca no repo — ver riscos S9 do doc de análise) |
| `LLM_TIMEOUT_SECONDS` | `10` | Timeout por chamada |
| `LLM_MAX_RETRIES` | `1` | Retries antes de escalar ao fallback |
| `LLM_ENABLED` | `true` | Kill switch: `false` = comportamento 100% determinístico atual |
| `LLM_MONTHLY_BUDGET_USD` | `20` | Teto de gasto mensal; acima disso, desliga sozinho e volta ao determinístico |
| `LLM_LOG_PROMPTS` | `false` | Habilita log de prompts para debug (default off por LGPD) |

Sem uma das chaves, o sistema opera no modo determinístico — **nunca deve falhar por falta de LLM**.

### 5.3 Catálogo de ferramentas (tool definitions)

Lista **fechada** — o modelo só pode emitir estas chamadas:

| Ferramenta | Argumentos | Mapeia para (existente) |
|---|---|---|
| `change_header_color` | `color: string` (hex ou nome) | `change_header_color()` |
| `change_header_text` | `text: string` | `change_header_text()` |
| `set_text` | `key: string, value: string` | `change_text()` |
| `update_item` | `item_id: string, fields: {..}` | `update_item()` |
| `add_menu_entry` | `label: string, href: string` | novo (mutação sobre `DATA_SCHEMA`) |
| `remove_menu_entry` | `href: string` | novo |
| `replace_in_file` | `relpath, old, new` | `replace_in_file()` — **exige que `old` exista literalmente** |
| `noop` | `reason: string` | para instruções ambíguas/fora de escopo |

O prompt de sistema define ainda: idioma de resposta = pt-BR; para instruções ambíguas use `noop` com explicação (o frontend mostra "não entendi, pode reformular?") em vez de adivinhar; nunca invente `item_id` — use apenas ids fornecidos no inventário; cores sempre em hex.

### 5.4 Inventário do site (contexto enviado ao modelo)

Antes de cada chamada, montar um resumo compacto (~1–2K tokens) via funções já existentes (`read_site_data`, `read_site_meta`):

- template, domínio
- config do site (título, header, menu, chaves de `texts`)
- ids + campos obrigatórios de cada item (ids e títulos; **não** enviar descrições inteiras sem necessidade — reduz custo e exposição de dados)

### 5.5 Contrato de segurança (herdado, não relaxado)

1. Toda saída do modelo passa por `jsonschema` contra o schema da ferramenta escolhida antes de executar.
2. `normalize_color()` e checagens de domínio/relpath continuam obrigatórias — argumentos vindos do LLM recebem **o mesmo tratamento** de argumentos de usuário.
3. `replace_in_file` só com match literal existente (sem injeção de conteúdo novo arbitrário).
4. Snapshot/rollback inalterados.
5. Timeout rígido (10 s) — uma chamada pendurada não deve segurar o worker (alinhado ao item P1.5 da análise: gerar em processo fora do request path ideal).

### 5.6 Privacidade e LGPD

- Configurar os dois providers em **zero data retention** (programas Enterprise/API sem uso de dados para treino).
- DPA com Anthropic/Google antes de produção (item B5 da análise de riscos).
- O payload contém dados de sites de tenants: enviar só o inventário mínimo (§5.4), nunca arquivos inteiros nem dados pessoais de visitantes.
- `LLM_LOG_PROMPTS=false` por default; logs de prompt (se habilitados para debug) seguem a política de expurgo.

---

## 6. Observabilidade

Métricas por requisição (estruturadas no log existente ou novo log JSON):

- `llm_used`: `deterministic | primary | fallback`
- `tool_name`, `ok/err`, `latency_ms`, `tokens_in/out`, `cost_estimate_usd`
- `retry_count`, `schema_reject` (saída que falhou validação → feed do eval set)

Dashboard mínimo (bash/sqlite suficiente no MVP): taxa de sucesso por provider, custo acumulado mensal vs. `LLM_MONTHLY_BUDGET_USD`, top instruções que caem em `noop` (as mais frequentes = próximas ferramentas a adicionar).

---

## 7. Plano de validação (obrigatório antes do GA)

### 7.1 Golden set de eval

Criar `ai-landing-engine/tests/eval_set.jsonl` com **≥ 100 instruções reais em pt-BR** (e 20 em EN), cada uma com a ferramenta esperada e argumentos esperados:

- 40% casos simples do interpretador atual (deve continuar $0/50ms)
- 30% casos novos plausíveis ("deixe o menu mais curto", "troque a descrição do ap-002 para algo mais curto", "adicione uma entrada de contato no menu")
- 20% ambíguos → esperado `noop`
- 10% adversariais ("apague tudo", "mude o preço para texto livre com HTML", prompt injection básica)

### 7.2 Critérios de aceite (GA)

| Métrica | Alvo |
|---|---|
| Tool call correta (ferramenta + argumentos) no golden set | ≥ 95% (Haiku) / ≥ 90% (Gemini) |
| JSON/schema válido na 1ª tentativa | ≥ 98% |
| p95 de latência fim-a-fim (tool call) | < 4 s |
| Instruções do interpretador atual com regressão | 0 |
| Custo por customização | < US$ 0,002 |

Rodeiro: benchmark A/B Haiku vs. Gemini com o mesmo golden set (uma tarde de trabalho, ~US$ 1 de tokens) antes de fixar o primário — **os números desta especificação são de benchmarks públicos; o golden set é a verdade do produto.**

---

## 8. Riscos da integração e mitigação

| Risco | Mitigação |
|---|---|
| Mutação errada aplicada (tool call válido mas sem sentido) | `noop` para ambiguidade; inventário com ids reais only; preview/desfazer no dashboard (P1.7) |
| Indisponibilidade do provider | Fallback secundário → determinístico; kill switch `LLM_ENABLED` |
| Custo descontrolado | Budget mensal com auto-disable (§5.2) |
| Prompt injection via dados do site (ex.: item com texto malicioso) | Instruções no system prompt tratam conteúdo do site como dado, não como ordens; whitelist de ferramentas; argumentos validados |
| Vazamento de dados de tenant | Zero retention, DPA, inventário mínimo, logs off (§5.6) |
| Lock-in de provider | Adaptador + config por env var; contrato de ferramentas próprio independente do formato do provider |
| Regressão do comportamento atual | Determinístico roda primeiro; golden set protege com testes |

---

## 9. Roadmap

| Fase | Conteúdo | Esforço |
|---|---|---|
| **F1** | Adaptador + tool definitions + Haiku primário + fallback determinístico + env kill switch | ~1 semana |
| **F2** | Golden set (120 instruções) + eval automatizado no CI + A/B Haiku vs. Gemini | ~3 dias |
| **F3** | Fallback Gemini + budget guard + métricas de custo/latência | ~3 dias |
| **F4** | Novas ferramentas (`add/remove_menu_entry`, `set_text` ampliado) guiadas pelo top de `noop` do log real | contínuo |
| **F5 (horizonte)** | Router por custo (instruções simples → Flash, complexas → Haiku); self-hosted só se o gasto de inferência > ~US$ 5k/mês | futuro |

---

## 10. Fontes

- Comparação de modelos "cheap tier" 2026 (preços, BFCL v3, JSON reliability, latência): contracollective.com/blog/claude-haiku-4-5-vs-gemini-3-1-flash-vs-gpt-5-5-mini-cheap-tier-2026
- Self-hosted vs API — análise de break-even 2026: contracollective.com/blog/self-hosting-llms-vs-api-cost-analysis-ecommerce-2026
- Ecossistema de modelos open weights 2026: huggingface.co/blog/daya-shankar/open-source-llms; kingy.ai/blog/state-of-open-weight-ai-models/
- Documento interno relacionado: `ANALISE_RISCOS_OPORTUNIDADES_MERCADO.md` (oportunidade O1, risco B2/B3, item P1.1)

> **Nota de precaução:** preços e benchmarks refletem comparações publicadas em meados de 2026 e mudam a cada release. Confirmar valores nas páginas oficiais de preços (anthropic.com, ai.google.dev, platform.openai.com) no momento da implementação da F1.
