## Why

O dono quer poder trocar o provedor de IA para o Gemini só editando o `.env`. Hoje isso não funciona direito:

1. **A chave é presa ao papel, não ao provedor.** `_providers()` liga o papel "primário" sempre a `ANTHROPIC_API_KEY` e o "fallback" a `GOOGLE_AI_API_KEY`. Com `LLM_PROVIDER_PRIMARY=google`, o Gemini seria chamado com a chave da Anthropic e falharia com 401 (`auth`), parecendo "IA indisponível".
2. **O agente em ciclo só fala com a Anthropic.** Com o Gemini como único provedor, o ciclo (leitura, pergunta, prévia) não roda e o agente cai no modo de uma chamada, sem aviso.
3. **Preço e verificação só conhecem a Anthropic.** O custo de modelos Gemini fora da tabela é estimado como se fosse Haiku (erra o orçamento), e `ops/check-llm.sh` só testa a Anthropic.

## What Changes

- **Uma chave por provedor**: `anthropic` usa `ANTHROPIC_API_KEY`; `google` (ou `gemini`, como apelido) usa `GOOGLE_AI_API_KEY`, em qualquer papel.
- **Troca só pelo `.env`**: `LLM_PROVIDER_PRIMARY=gemini` basta; o modelo padrão é o do provedor escolhido se `LLM_MODEL_PRIMARY` estiver vazio. Um provedor que aparece nos dois papéis é usado uma vez.
- **O ciclo funciona com o Gemini**: a conversa com ferramentas de leitura, pergunta e edição também roda sobre a API do Gemini, e o provedor primário configurado é o que o ciclo usa.
- **Custos corretos**: tabela de preços por modelo com padrão por provedor; modelo desconhecido do Gemini não é cobrado como Haiku.
- **`ops/check-llm.sh` e a documentação** cobrem os dois provedores, e o `.env.example` mostra os dois cenários.

## Capabilities

### Modified Capabilities
- `ai-site-customizer`: seleção de provedor pelo ambiente, ciclo com o Gemini, custo por provedor e verificação do provedor.

## Impact

`ai-landing-engine/llm_adapter.py` (provedores, preços), `agent_loop.py` (conversa por provedor), `ops/check-llm.sh`, `.env.example`, `ai-landing-engine/LLM_SETUP.md`, `ops/DEPLOY.md`, testes do motor e do script. Nenhuma mudança de borda nem de painel.
