## 1. Edge

- [x] 1.1 `handle_agent`: montar o `422` como objeto (`error`, `code`, `result`) e acrescentar `code` ao erro de `site_agent.py`
- [x] 1.2 Cobrar `ai_customizations` só quando o agente aplica a alteração (`handle_agent` devolve sucesso ou falha)

## 2. Painel

- [x] 2.1 `sendInstruction`: mostrar o motivo do servidor, dicas de exemplos para `not_understood` e aviso de IA desligada para `llm_unavailable`
- [x] 2.2 Descobrir por que o painel chama `/api/admin/affiliates` e `/api/admin/subscriptions`: a tela já só carrega para administradores; o 404 vem do roteamento por host (rotas de administrador só existem no domínio de administração). O painel agora explica isso em vez de mostrar erro genérico

## 3. Tests

- [x] 3.1 Teste de plataforma: instrução não entendida devolve `422` com objeto, `code` e sem consumir cota; sucesso consome
- [x] 3.2 Verificação no navegador: o Agente de IA mostra a mensagem real e o console não tem chamadas `/api/admin/*` de conta comum
- [x] 3.3 `openspec validate fix-agent-apply-error --strict` e suíte do navegador
