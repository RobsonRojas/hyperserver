## Context

`handle_agent` roda `site_agent.py apply` e devolve `422` quando o código de saída não é zero. O `json{{"error", x}, "result", r}` tem três elementos, e o nlohmann só cria objeto quando todos são pares; aqui vira array. O `/api/agent` conta `ai_customizations` antes de executar, então uma instrução não entendida gasta cota.

## Decisions

### D1. Corpo do 422 como objeto
Montar com `json::object()` e atribuir campos. `code` derivado do texto do engine: começa com `instruction not understood` → `not_understood`; contém `LLMUnavailable`/`LLM_ENABLED` → `llm_unavailable`; senão `invalid`. Melhor que depender do texto: pedir ao `site_agent.py` que inclua `code` no JSON de erro, mantendo o `error` atual; o edge usa `code` se existir.

### D2. Cota só em sucesso
Verificar o limite antes (`billing_gate`) e incrementar o contador somente quando `handle_agent` responde sucesso. `handle_agent` passa a devolver `bool`.

### D3. Mensagem no painel
`sendInstruction` usa `data.error` (agora presente) e, para `not_understood`, acrescenta uma dica com 3 exemplos reais do interpretador por regras. O texto sobre o modo de IA vem de `code: "llm_unavailable"`.

### D4. 404 de administrador
Localizar quem chama `/api/admin/*` fora das telas de administrador (a tela do site ou o carregamento inicial) e proteger com `user.is_admin`. Se vierem de um administrador de verdade, tratar como bug separado e registrar.

## Risks / Trade-offs

- Não contar a cota em falhas permite tentativas ilimitadas de instruções inválidas: o limite de taxa geral da API continua valendo, e cada tentativa roda um processo de 60 s no máximo.
- Não está confirmado em produção se a chave de LLM está configurada; a mudança só torna o motivo visível.
