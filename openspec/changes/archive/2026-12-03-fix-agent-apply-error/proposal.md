## Why

Em produção, ao clicar em "Aplicar" no Agente de IA, o painel mostra só "Ocorreu um erro." e o console registra `POST /api/agent 422`. Duas causas, confirmadas no código e reproduzidas localmente:

1. O `422` é a resposta esperada quando o customizador não entende a instrução (`{"error": "instruction not understood: ..."}`): sem chave de LLM, ou com `LLM_ENABLED=false`, só o interpretador por regras roda. Faltava dizer isso ao usuário.
2. O motivo nunca chega à tela: em `handle_agent` (`routes.h`) o JSON do `422` é montado como `json{{"error", ...}, "result", result}`, que o nlohmann interpreta como **array** e não como objeto. O painel lê `data.error`, não acha, e mostra a mensagem genérica.

Os `404` de `/api/admin/affiliates` e `/api/admin/subscriptions` no mesmo console são de outra natureza (rotas de administrador respondem 404 a quem não é administrador) e entram aqui só para ser investigados e, se vierem de uma chamada indevida do painel, silenciados.

## What Changes

- **Edge**: o `422` do agente passa a ser um objeto `{"error": <mensagem>, "code": "not_understood"|"llm_unavailable"|"invalid", "result": ...}` válido.
- **Edge**: erros do agente não consomem a cota `ai_customizations` quando a instrução não é entendida ou o LLM está indisponível (hoje a tentativa é contada antes de executar).
- **Painel**: mostra a mensagem do servidor e, para `not_understood`, orienta com exemplos de instruções aceitas e informa se o modo de IA está desligado.
- **Painel**: investigar de onde vêm as chamadas `/api/admin/affiliates` e `/api/admin/subscriptions` para contas que não são administradoras e removê-las, se forem do painel.
- **Teste**: regressão para o formato do `422` e para a mensagem exibida.

## Capabilities

### New Capabilities

(nenhuma)

### Modified Capabilities

- `ai-site-customizer-ui`: o requisito de aplicar alterações passa a exigir que falhas sejam explicadas ao usuário com o motivo real.

## Impact

- `edge-host/src/routes.h` (`handle_agent`, cobrança do contador), `admin-panel/index.html` (`sendInstruction` e chamadas de administrador), testes em `tests/` e `tests/browser/`.
- Sem mudança de banco nem de dependência.
